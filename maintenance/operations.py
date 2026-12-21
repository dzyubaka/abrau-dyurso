import json
import uuid
from calendar import monthrange
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from config.api_errors import BusinessError
from core.models import AuditLog, Employee, Equipment
from quality.models import Sanitation, SanitationPlan

from .models import (
    CalibrationReport, Downtime, MaintenanceNorm, MaintenanceWork,
    PMSchedule, PMScheduleItem, RepairRequest,
)


ERRORS = {
    'INVALID_STATE': 'Операция недоступна в текущем состоянии записи.',
    'EQUIPMENT_MISMATCH': 'Связанные записи относятся к разному оборудованию.',
    'CALIBRATION_REQUIRED': 'Для завершения работы необходимо оформить протокол калибровки.',
    'CALIBRATION_FAILED': 'Оборудование не прошло калибровку.',
    'EXECUTOR_REQUIRED': 'Операцию может выполнить только назначенный исполнитель.',
    'REFERENCE_REQUIRED': 'Укажите заявку на ремонт или позицию графика ППР.',
    'DOWNTIME_CLOSED': 'Простой уже закрыт.',
    'DOWNTIME_ALREADY_OPEN': 'Для оборудования уже зарегистрирован незакрытый простой.',
    'IDEMPOTENCY_CONFLICT': 'Ключ повторного запроса уже использован с другими данными.',
}

_IDEMPOTENT_OBJECT_TYPES = (
    'repair_request', 'maintenance_work', 'calibration_report', 'downtime',
    'maintenance_norm', 'pm_schedule', 'pm_schedule_item', 'sanitation',
)


def _audit(employee, object_type, object_id, action, *, key=None, fingerprint=None, **changes):
    if key is not None:
        changes = {'key': str(key), 'fingerprint': fingerprint, **changes}
    AuditLog.objects.create(
        user_id=employee.user_id,
        logged_at=timezone.now(),
        object_type=object_type,
        object_id=object_id,
        action=action,
        changes=json.dumps(changes, ensure_ascii=False, default=str),
    )


def _existing_idempotency(employee, key, object_type, action, fingerprint, model):
    if key is None:
        return None

    # Serializes requests from the same user so two concurrent retries cannot
    # both pass the lookup before either one writes its audit record.
    Employee.objects.select_for_update().get(pk=employee.pk)
    event = AuditLog.objects.filter(
        user_id=employee.user_id,
        object_type__in=_IDEMPOTENT_OBJECT_TYPES,
        logged_at__gt=timezone.now() - timedelta(hours=24),
        changes__startswith='{"key": "' + str(key) + '"',
    ).order_by('-logged_at', '-id').first()
    if event is None:
        return None

    changes = json.loads(event.changes or '{}')
    if (
        event.object_type != object_type
        or event.action != action
        or changes.get('fingerprint') != fingerprint
    ):
        raise BusinessError('IDEMPOTENCY_CONFLICT', ERRORS['IDEMPOTENCY_CONFLICT'])
    return model.objects.get(pk=event.object_id)


def _number(prefix):
    return f'{prefix}-{uuid.uuid4().hex[:12].upper()}'


def _check_calibration_equipment(equipment, work_type):
    if work_type == 'calibration' and not equipment.is_measuring:
        raise BusinessError('INVALID_STATE', 'Для выбранного оборудования калибровка не предусмотрена.')


@transaction.atomic
def create_maintenance_norm(
    *, employee, equipment, work_type, interval_days=None, labor_hours=None,
    downtime_hours=None, doc=None, key, fingerprint,
):
    existing = _existing_idempotency(
        employee, key, 'maintenance_norm', 'create', fingerprint, MaintenanceNorm,
    )
    if existing is not None:
        return existing

    equipment = Equipment.objects.select_for_update().get(pk=equipment.pk)
    _check_calibration_equipment(equipment, work_type)
    norm = MaintenanceNorm.objects.create(
        equipment=equipment,
        work_type=work_type,
        interval_days=interval_days,
        labor_hours=labor_hours,
        downtime_hours=downtime_hours,
        doc=doc,
    )
    _audit(
        employee, 'maintenance_norm', norm.pk, 'create', key=key,
        fingerprint=fingerprint, equipment_id=equipment.pk, work_type=work_type,
        interval_days=interval_days, labor_hours=labor_hours,
        downtime_hours=downtime_hours, doc_id=doc.pk if doc else None,
    )
    return norm


@transaction.atomic
def create_pm_schedule(*, employee, period_start, period_end, version, key, fingerprint):
    existing = _existing_idempotency(
        employee, key, 'pm_schedule', 'create', fingerprint, PMSchedule,
    )
    if existing is not None:
        return existing
    if period_end < period_start:
        raise ValidationError({'period_end': 'Конец периода не может быть раньше его начала.'})

    schedule = PMSchedule.objects.create(
        period_start=period_start,
        period_end=period_end,
        version=version,
        compiled_by=employee,
        status='draft',
    )
    _audit(
        employee, 'pm_schedule', schedule.pk, 'create', key=key,
        fingerprint=fingerprint, period_start=period_start,
        period_end=period_end, version=version, status='draft',
    )
    return schedule


@transaction.atomic
def add_pm_schedule_item(
    *, employee, schedule_id, equipment, norm, planned_date,
    planned_labor_hours=None, window_agreed=None, key, fingerprint,
):
    existing = _existing_idempotency(
        employee, key, 'pm_schedule_item', 'create', fingerprint, PMScheduleItem,
    )
    if existing is not None:
        return existing

    schedule = get_object_or_404(PMSchedule.objects.select_for_update(), pk=schedule_id)
    if schedule.status != 'draft':
        raise BusinessError('INVALID_STATE', 'Добавлять позиции можно только в черновик графика ППР.')
    if norm.equipment_id != equipment.pk:
        raise BusinessError('EQUIPMENT_MISMATCH', ERRORS['EQUIPMENT_MISMATCH'])
    if not schedule.period_start <= planned_date <= schedule.period_end:
        raise ValidationError({'planned_date': 'Плановая дата должна находиться внутри периода графика.'})

    if planned_labor_hours is None:
        planned_labor_hours = norm.labor_hours
    item = PMScheduleItem.objects.create(
        schedule=schedule,
        equipment=equipment,
        norm=norm,
        planned_date=planned_date,
        planned_labor_hours=planned_labor_hours,
        window_agreed=window_agreed,
        status='planned',
    )
    _audit(
        employee, 'pm_schedule_item', item.pk, 'create', key=key,
        fingerprint=fingerprint, schedule_id=schedule.pk,
        equipment_id=equipment.pk, norm_id=norm.pk,
        planned_date=planned_date, planned_labor_hours=planned_labor_hours,
        window_agreed=window_agreed, status='planned',
    )
    return item


@transaction.atomic
def approve_pm_schedule(*, schedule_id, employee, key, fingerprint):
    existing = _existing_idempotency(
        employee, key, 'pm_schedule', 'approve', fingerprint, PMSchedule,
    )
    if existing is not None:
        return existing

    schedule = get_object_or_404(PMSchedule.objects.select_for_update(), pk=schedule_id)
    if schedule.status != 'draft':
        raise BusinessError('INVALID_STATE', 'Утвердить можно только черновик графика ППР.')
    items = list(PMScheduleItem.objects.select_for_update().filter(schedule=schedule))
    if not items:
        raise ValidationError('Нельзя утвердить график без плановых позиций.')
    if any(item.window_agreed is not True for item in items):
        raise ValidationError('Для утверждения необходимо согласовать производственные окна всех позиций.')
    if any(
        item.equipment_id != item.norm.equipment_id
        or not schedule.period_start <= item.planned_date <= schedule.period_end
        for item in items
    ):
        raise BusinessError('INVALID_STATE', 'В графике есть позиция с несоответствующим оборудованием или датой.')

    schedule.status = 'approved'
    schedule.approved_by = employee
    schedule.approved_on = timezone.localdate()
    schedule.save(update_fields=('status', 'approved_by', 'approved_on'))
    _audit(
        employee, 'pm_schedule', schedule.pk, 'approve', key=key,
        fingerprint=fingerprint, status='approved',
        approved_on=schedule.approved_on,
    )
    return schedule


def _require_executor(work, employee):
    if work.executor_id != employee.pk:
        raise PermissionDenied(ERRORS['EXECUTOR_REQUIRED'])


@transaction.atomic
def register_repair_request(*, employee, equipment, failure_description, priority, key, fingerprint):
    existing = _existing_idempotency(
        employee, key, 'repair_request', 'create', fingerprint, RepairRequest,
    )
    if existing is not None:
        return existing

    request = RepairRequest.objects.create(
        request_no=_number('RR'),
        equipment=equipment,
        registered_at=timezone.now(),
        requested_by=employee,
        failure_description=failure_description,
        priority=priority,
        status='registered',
    )
    _audit(
        employee, 'repair_request', request.pk, 'create', key=key,
        fingerprint=fingerprint, status='registered',
        equipment_id=equipment.pk, priority=priority, failure_description=failure_description,
    )
    return request


@transaction.atomic
def assign_work(
    *, employee, equipment, executor, work_type, request=None, schedule_item=None,
    key, fingerprint,
):
    existing = _existing_idempotency(
        employee, key, 'maintenance_work', 'assign', fingerprint, MaintenanceWork,
    )
    if existing is not None:
        return existing
    if request is None and schedule_item is None:
        raise BusinessError('REFERENCE_REQUIRED', ERRORS['REFERENCE_REQUIRED'])

    executor = Employee.objects.select_for_update(of=('self',)).select_related('user').get(pk=executor.pk)
    if not executor.is_active or executor.user_id is None or not executor.user.is_active:
        raise ValidationError({'executor_id': 'Исполнитель должен быть активным сотрудником с действующей учётной записью.'})

    if request is not None:
        request = RepairRequest.objects.select_for_update().get(pk=request.pk)
    if schedule_item is not None:
        schedule_item = PMScheduleItem.objects.select_for_update().select_related(
            'schedule', 'norm',
        ).get(pk=schedule_item.pk)

    if request is not None and request.equipment_id != equipment.pk:
        raise BusinessError('EQUIPMENT_MISMATCH', ERRORS['EQUIPMENT_MISMATCH'])
    if schedule_item is not None and (
        schedule_item.equipment_id != equipment.pk
        or schedule_item.norm.equipment_id != equipment.pk
    ):
        raise BusinessError('EQUIPMENT_MISMATCH', ERRORS['EQUIPMENT_MISMATCH'])
    if request is not None:
        if request.status != 'registered':
            raise BusinessError('INVALID_STATE', ERRORS['INVALID_STATE'])
        if work_type != 'repair':
            raise ValidationError({'work_type': 'По заявке на неисправность назначается работа типа repair.'})
    if schedule_item is not None:
        if schedule_item.schedule.status != 'approved':
            raise BusinessError('INVALID_STATE', 'Работу можно назначить только по утверждённому графику ППР.')
        if schedule_item.status != 'planned':
            raise BusinessError('INVALID_STATE', 'Позиция графика уже выполнена или отменена.')
        if schedule_item.norm.work_type != work_type:
            raise ValidationError({'work_type': 'Вид работы должен соответствовать нормативу графика ППР.'})
        if not (
            schedule_item.schedule.period_start
            <= schedule_item.planned_date
            <= schedule_item.schedule.period_end
        ):
            raise BusinessError('INVALID_STATE', 'Плановая дата выходит за границы периода графика ППР.')
        if MaintenanceWork.objects.filter(schedule_item=schedule_item).exists():
            raise BusinessError('INVALID_STATE', 'Для позиции графика уже назначена работа.')

    _check_calibration_equipment(equipment, work_type)
    work = MaintenanceWork.objects.create(
        work_no=_number('MW'),
        equipment=equipment,
        work_type=work_type,
        request=request,
        schedule_item=schedule_item,
        assigned_by=employee,
        executor=executor,
        assigned_at=timezone.now(),
        status='assigned',
    )
    if request is not None:
        request.status = 'assigned'
        request.save(update_fields=('status',))
    _audit(
        employee, 'maintenance_work', work.pk, 'assign', key=key,
        fingerprint=fingerprint,
        equipment_id=equipment.pk,
        work_type=work_type,
        executor_id=executor.pk,
        request_id=request.pk if request is not None else None,
        schedule_item_id=schedule_item.pk if schedule_item is not None else None,
    )
    return work


@transaction.atomic
def complete_work(
    *, work_id, employee, started_at, finished_at, labor_hours_fact,
    result_description, act_no, key, fingerprint,
):
    existing = _existing_idempotency(
        employee, key, 'maintenance_work', 'complete', fingerprint, MaintenanceWork,
    )
    if existing is not None:
        return existing

    work = get_object_or_404(MaintenanceWork.objects.select_for_update(), pk=work_id)
    if work.status not in ('assigned', 'returned'):
        raise BusinessError('INVALID_STATE', ERRORS['INVALID_STATE'])
    _require_executor(work, employee)
    if finished_at < started_at:
        raise ValidationError({'finished_at': 'Окончание работы не может быть раньше начала.'})
    if work.work_type == 'calibration':
        report = CalibrationReport.objects.filter(work=work).order_by('-calibrated_on', '-id').first()
        if report is None:
            raise BusinessError('CALIBRATION_REQUIRED', ERRORS['CALIBRATION_REQUIRED'])
        if not (started_at.date() <= report.calibrated_on <= finished_at.date()):
            raise ValidationError({'calibrated_on': 'Дата калибровки должна попадать в период выполнения работы.'})

    work.started_at = started_at
    work.finished_at = finished_at
    work.labor_hours_fact = labor_hours_fact
    work.result_description = result_description
    work.act_no = act_no
    work.status = 'completed'
    work.save(update_fields=(
        'started_at', 'finished_at', 'labor_hours_fact', 'result_description', 'act_no', 'status',
    ))
    _audit(
        employee, 'maintenance_work', work.pk, 'complete', key=key,
        fingerprint=fingerprint, status='completed',
        started_at=started_at, finished_at=finished_at,
        labor_hours_fact=labor_hours_fact, result_description=result_description, act_no=act_no,
    )
    return work


@transaction.atomic
def add_calibration_report(
    *, work_id, employee, report_no, method_doc, calibrated_on,
    result, error_value=None, next_due_on=None, key, fingerprint,
):
    existing = _existing_idempotency(
        employee, key, 'calibration_report', 'create', fingerprint, CalibrationReport,
    )
    if existing is not None:
        return existing

    # Idempotency must be checked first: a legitimate replay has the same
    # report_no as the existing record and must return that record, not fail
    # serializer-level uniqueness validation. New requests still cannot reuse
    # a report number belonging to another calibration report.
    if CalibrationReport.objects.filter(report_no=report_no).exists():
        raise BusinessError('DUPLICATE_KEY', 'Протокол калибровки с таким номером уже существует.')

    work = get_object_or_404(MaintenanceWork.objects.select_for_update(), pk=work_id)
    if work.work_type != 'calibration' or work.status not in ('assigned', 'returned'):
        raise BusinessError('INVALID_STATE', ERRORS['INVALID_STATE'])
    _require_executor(work, employee)
    _check_calibration_equipment(work.equipment, work.work_type)
    if next_due_on is not None and next_due_on < calibrated_on:
        raise ValidationError({'next_due_on': 'Следующая дата калибровки не может быть раньше даты проведения.'})

    report = CalibrationReport.objects.create(
        report_no=report_no,
        work=work,
        equipment=work.equipment,
        method_doc=method_doc,
        calibrated_on=calibrated_on,
        executor=employee,
        result=result,
        error_value=str(error_value) if error_value is not None else None,
        next_due_on=next_due_on,
    )
    _audit(
        employee, 'calibration_report', report.pk, 'create', key=key,
        fingerprint=fingerprint, work_id=work.pk, report_no=report_no,
        calibrated_on=calibrated_on, result=result,
    )
    return report


def _add_months(day, months):
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, monthrange(year, month)[1]))


def _calibration_due(equipment):
    if not equipment.is_measuring:
        return False
    latest = CalibrationReport.objects.filter(equipment=equipment).order_by(
        '-calibrated_on', '-id',
    ).first()
    if latest is None or latest.result != 'pass':
        return True
    due_on = latest.next_due_on
    if due_on is None and equipment.calibration_interval_m:
        due_on = _add_months(latest.calibrated_on, equipment.calibration_interval_m)
    return due_on is None or due_on < timezone.localdate()


@transaction.atomic
def decide_acceptance(*, work_id, employee, decision, reason=None, key, fingerprint):
    action = 'accept' if decision == 'accept' else 'return'
    existing = _existing_idempotency(
        employee, key, 'maintenance_work', action, fingerprint, MaintenanceWork,
    )
    if existing is not None:
        return existing

    work = get_object_or_404(MaintenanceWork.objects.select_for_update(), pk=work_id)
    if work.status != 'completed':
        raise BusinessError('INVALID_STATE', ERRORS['INVALID_STATE'])
    if decision == 'return':
        work.status = 'returned'
        work.save(update_fields=('status',))
        _audit(
            employee, 'maintenance_work', work.pk, 'return', key=key,
            fingerprint=fingerprint, reason=reason,
        )
        return work

    if work.work_type == 'calibration':
        report = CalibrationReport.objects.filter(work=work).order_by('-calibrated_on', '-id').first()
        if report is None:
            raise BusinessError('CALIBRATION_REQUIRED', ERRORS['CALIBRATION_REQUIRED'])
        if report.result != 'pass':
            raise BusinessError('CALIBRATION_FAILED', ERRORS['CALIBRATION_FAILED'])

    work.status = 'accepted'
    work.accepted_by = employee
    work.accepted_at = timezone.now()
    work.save(update_fields=('status', 'accepted_by', 'accepted_at'))

    if work.request_id:
        request = RepairRequest.objects.select_for_update().get(pk=work.request_id)
        request.status = 'closed'
        request.save(update_fields=('status',))
    if work.schedule_item_id:
        schedule_item = PMScheduleItem.objects.select_for_update().get(pk=work.schedule_item_id)
        schedule_item.status = 'done'
        schedule_item.save(update_fields=('status',))

    event_id = str(uuid.uuid4())
    _audit(
        employee, 'maintenance_work', work.pk, 'accept', key=key,
        fingerprint=fingerprint,
        event_id=event_id,
        schema_version=1,
        event_type='maintenance.work_accepted',
        maintenance_work_id=work.pk,
        work_no=work.work_no,
        equipment_id=work.equipment_id,
        finished_at=work.finished_at.isoformat() if work.finished_at else None,
    )
    return work


@transaction.atomic
def register_downtime(
    *, employee, equipment, started_at, finished_at=None, reason,
    request=None, work=None, key, fingerprint,
):
    existing = _existing_idempotency(
        employee, key, 'downtime', 'create', fingerprint, Downtime,
    )
    if existing is not None:
        return existing

    equipment = Equipment.objects.select_for_update().get(pk=equipment.pk)
    if request is not None:
        request = RepairRequest.objects.select_for_update().get(pk=request.pk)
        if request.equipment_id != equipment.pk:
            raise BusinessError('EQUIPMENT_MISMATCH', ERRORS['EQUIPMENT_MISMATCH'])
    if work is not None:
        work = MaintenanceWork.objects.select_for_update().get(pk=work.pk)
        if work.equipment_id != equipment.pk:
            raise BusinessError('EQUIPMENT_MISMATCH', ERRORS['EQUIPMENT_MISMATCH'])
    if finished_at is not None and finished_at < started_at:
        raise ValidationError({'finished_at': 'Окончание простоя не может быть раньше начала.'})
    if finished_at is None and Downtime.objects.filter(
        equipment=equipment, finished_at__isnull=True,
    ).exists():
        raise BusinessError('DOWNTIME_ALREADY_OPEN', ERRORS['DOWNTIME_ALREADY_OPEN'])

    downtime = Downtime.objects.create(
        equipment=equipment,
        started_at=started_at,
        finished_at=finished_at,
        reason=reason,
        request=request,
        work=work,
        recorded_by=employee,
    )
    _audit(
        employee, 'downtime', downtime.pk, 'create', key=key,
        fingerprint=fingerprint, equipment_id=equipment.pk,
        started_at=started_at, finished_at=finished_at, reason=reason,
        request_id=request.pk if request is not None else None,
        work_id=work.pk if work is not None else None,
    )
    return downtime


@transaction.atomic
def close_downtime(*, downtime_id, employee, finished_at):
    downtime = get_object_or_404(Downtime.objects.select_for_update(), pk=downtime_id)
    if downtime.finished_at is not None:
        raise BusinessError('DOWNTIME_CLOSED', ERRORS['DOWNTIME_CLOSED'])
    if finished_at < downtime.started_at:
        raise ValidationError({'finished_at': 'Окончание простоя не может быть раньше начала.'})
    downtime.finished_at = finished_at
    downtime.save(update_fields=('finished_at',))
    _audit(
        employee, 'downtime', downtime.pk, 'close', finished_at=finished_at,
        duration_minutes=downtime_duration(downtime),
    )
    return downtime


def downtime_duration(downtime):
    if downtime.finished_at is None:
        return None
    return int((downtime.finished_at - downtime.started_at).total_seconds() // 60)


def equipment_readiness(equipment):
    active_work = MaintenanceWork.objects.filter(equipment=equipment).exclude(status='accepted').exists()
    open_request = RepairRequest.objects.filter(equipment=equipment).exclude(status='closed').exists()
    open_downtime = Downtime.objects.filter(equipment=equipment, finished_at__isnull=True).exists()
    calibration_due = _calibration_due(equipment)

    latest_accepted_repair = MaintenanceWork.objects.filter(
        equipment=equipment, work_type='repair', status='accepted',
    ).order_by('-accepted_at', '-id').first()
    sanitation_required = SanitationPlan.objects.filter(
        Q(equipment=equipment) | Q(department_id=equipment.department_id),
    ).exists()
    latest_sanitation = Sanitation.objects.filter(
        Q(equipment=equipment)
        | Q(equipment__isnull=True, department_id=equipment.department_id),
    ).order_by('-performed_at', '-id').first()
    sanitation_blocked = bool(
        latest_sanitation
        and (
            latest_sanitation.ready_status == 'запрещено'
            or latest_sanitation.check_result == 'неудовлетворительно'
        )
    )
    sanitation_pending = False
    if latest_accepted_repair is not None and sanitation_required:
        sanitation = Sanitation.objects.filter(
            maintenance_work=latest_accepted_repair,
        ).order_by('-performed_at', '-id').first()
        sanitation_pending = not (
            sanitation is not None
            and sanitation.checked_by_id is not None
            and (
                sanitation.equipment_id == equipment.pk
                or (sanitation.equipment_id is None and sanitation.department_id == equipment.department_id)
            )
            and sanitation.ready_status == 'допущено'
            and sanitation.check_result == 'удовлетворительно'
            and latest_accepted_repair.finished_at is not None
            and sanitation.performed_at >= latest_accepted_repair.finished_at
        )

    equipment_status_blocked = equipment.status not in ('in_operation', 'в работе')
    sanitation_blocked = sanitation_blocked or equipment.status in (
        'на санобработке', 'запрещено к использованию', 'выведено',
        'under_sanitation', 'prohibited', 'decommissioned',
    )
    return {
        'is_ready': not (
            open_request or active_work or open_downtime or calibration_due
            or sanitation_pending or sanitation_blocked or equipment_status_blocked
        ),
        'open_request': open_request,
        'active_work': active_work,
        'open_downtime': open_downtime,
        'calibration_due': calibration_due,
        'sanitation_pending': sanitation_pending,
        'sanitation_blocked': sanitation_blocked,
        'equipment_status_blocked': equipment_status_blocked,
    }
