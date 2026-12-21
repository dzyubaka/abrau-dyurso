import json
from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from config.api_errors import BusinessError
from core.models import AuditLog, Department, Equipment
from maintenance import operations as maintenance_operations
from maintenance.models import Downtime, MaintenanceWork

from .models import Sanitation, SanitationPlan


ERRORS = {
    'SANITATION_TARGET_REQUIRED': 'Укажите оборудование или участок санитарной обработки.',
    'SANITATION_PLAN_MISMATCH': 'График санитарной обработки не относится к указанному объекту.',
    'MAINTENANCE_WORK_REQUIRED': 'После ремонта можно оформить санитарную обработку только для принятой работы.',
    'MAINTENANCE_WORK_MISMATCH': 'Работа ТОиР относится к другому оборудованию.',
    'SANITATION_TIME_INVALID': 'Санитарная обработка должна быть выполнена после завершения ремонта.',
    'SANITATION_CHECKED': 'Проверка этой санитарной обработки уже зарегистрирована.',
    'SANITATION_DOWNTIME_CONFLICT': 'Для оборудования уже связан другой незакрытый простой.',
    'SANITATION_RECHECK_REQUIRED': 'Повторная обработка должна ссылаться на предыдущую отрицательную проверку того же объекта.',
}


def _audit(employee, object_type, object_id, action, **changes):
    AuditLog.objects.create(
        user_id=employee.user_id,
        logged_at=timezone.now(),
        object_type=object_type,
        object_id=object_id,
        action=action,
        changes=json.dumps(changes, ensure_ascii=False, default=str),
    )


@transaction.atomic
def register_sanitation(
    *, employee, plan=None, equipment=None, department=None, maintenance_work=None,
    performed_at, detergent=None, concentration=None, temperature=None,
    duration_min=None, previous_sanitation=None, key, fingerprint,
):
    existing = maintenance_operations._existing_idempotency(
        employee, key, 'sanitation', 'create', fingerprint, Sanitation,
    )
    if existing is not None:
        return existing

    if previous_sanitation is not None:
        previous_sanitation = Sanitation.objects.select_for_update().get(pk=previous_sanitation.pk)
        if equipment is None and department is None and plan is None:
            equipment_id = previous_sanitation.equipment_id
            department_id = previous_sanitation.department_id
            plan_id = previous_sanitation.plan_id
            equipment = Equipment.objects.filter(pk=equipment_id).first() if equipment_id else None
            department = Department.objects.filter(pk=department_id).first() if department_id else None
            plan = SanitationPlan.objects.filter(pk=plan_id).first() if plan_id else None

    if equipment is None and department is None and plan is None:
        raise ValidationError({'equipment_id': ERRORS['SANITATION_TARGET_REQUIRED']})

    if equipment is not None:
        equipment = Equipment.objects.select_for_update().select_related('department').get(pk=equipment.pk)
        if department is not None and department.pk != equipment.department_id:
            raise BusinessError('SANITATION_PLAN_MISMATCH', ERRORS['SANITATION_PLAN_MISMATCH'])
        department = equipment.department

    if plan is not None:
        plan = SanitationPlan.objects.select_for_update().select_related('equipment', 'department').get(pk=plan.pk)
        if plan.approved_by_id is None:
            raise BusinessError('SANITATION_PLAN_MISMATCH', 'Для регистрации по графику требуется утверждённый план.')
        if plan.equipment_id is not None:
            if equipment is not None and equipment.pk != plan.equipment_id:
                raise BusinessError('SANITATION_PLAN_MISMATCH', ERRORS['SANITATION_PLAN_MISMATCH'])
            equipment = Equipment.objects.select_for_update().select_related('department').get(pk=plan.equipment_id)
            department = equipment.department
        else:
            if department is not None and department.pk != plan.department_id:
                raise BusinessError('SANITATION_PLAN_MISMATCH', ERRORS['SANITATION_PLAN_MISMATCH'])
            department = plan.department
            if equipment is not None and equipment.department_id != department.pk:
                raise BusinessError('SANITATION_PLAN_MISMATCH', ERRORS['SANITATION_PLAN_MISMATCH'])

    if equipment is None and department is None:
        raise ValidationError({'equipment_id': ERRORS['SANITATION_TARGET_REQUIRED']})

    if previous_sanitation is not None:
        same_target = (
            previous_sanitation.equipment_id == (equipment.pk if equipment else None)
            and previous_sanitation.department_id == (department.pk if department else None)
        )
        if (
            previous_sanitation.checked_by_id is None
            or previous_sanitation.check_result != 'неудовлетворительно'
            or not same_target
        ):
            raise BusinessError('SANITATION_RECHECK_REQUIRED', ERRORS['SANITATION_RECHECK_REQUIRED'])
        if previous_sanitation.maintenance_work_id and maintenance_work is None:
            maintenance_work = previous_sanitation.maintenance_work
        if previous_sanitation.plan_id and plan is None:
            plan = previous_sanitation.plan

    if maintenance_work is not None:
        maintenance_work = MaintenanceWork.objects.select_for_update().get(pk=maintenance_work.pk)
        if equipment is not None and maintenance_work.equipment_id != equipment.pk:
            raise BusinessError('MAINTENANCE_WORK_MISMATCH', ERRORS['MAINTENANCE_WORK_MISMATCH'])
        if equipment is None and (
            department is None or maintenance_work.equipment.department_id != department.pk
        ):
            raise BusinessError('MAINTENANCE_WORK_MISMATCH', ERRORS['MAINTENANCE_WORK_MISMATCH'])
        if maintenance_work.work_type != 'repair' or maintenance_work.status != 'accepted':
            raise BusinessError('MAINTENANCE_WORK_REQUIRED', ERRORS['MAINTENANCE_WORK_REQUIRED'])
        if maintenance_work.finished_at is None or performed_at < maintenance_work.finished_at:
            raise BusinessError('SANITATION_TIME_INVALID', ERRORS['SANITATION_TIME_INVALID'])

    sanitation = Sanitation.objects.create(
        plan=plan, equipment=equipment, department=department,
        is_unscheduled=plan is None,
        maintenance_work=maintenance_work, performed_at=performed_at, operator=employee,
        detergent=detergent, concentration=concentration, temperature=temperature,
        duration_min=duration_min, ready_status='запрещено',
    )

    downtime_equipment = equipment or (maintenance_work.equipment if maintenance_work else None)
    if downtime_equipment is not None:
        downtime = Downtime.objects.select_for_update().filter(
            equipment=downtime_equipment, finished_at__isnull=True,
        ).order_by('started_at', 'id').first()
        if downtime is not None:
            if downtime.sanitation_id is not None:
                raise BusinessError('SANITATION_DOWNTIME_CONFLICT', ERRORS['SANITATION_DOWNTIME_CONFLICT'])
            downtime.sanitation = sanitation
            downtime.save(update_fields=('sanitation',))
            _audit(employee, 'downtime', downtime.pk, 'link_sanitation', sanitation_id=sanitation.pk)
        else:
            finished_at = performed_at + timedelta(minutes=duration_min) if duration_min is not None else None
            downtime = Downtime.objects.create(
                equipment=downtime_equipment, started_at=performed_at, finished_at=finished_at,
                reason='sanitation', sanitation=sanitation, recorded_by=employee,
            )
            _audit(employee, 'downtime', downtime.pk, 'create', equipment_id=downtime_equipment.pk,
                   sanitation_id=sanitation.pk, reason='sanitation', started_at=performed_at,
                   finished_at=finished_at)

    _audit(employee, 'sanitation', sanitation.pk, 'create', key=str(key), fingerprint=fingerprint,
           plan_id=plan.pk if plan else None, equipment_id=equipment.pk if equipment else None,
           department_id=department.pk if department else None,
           maintenance_work_id=maintenance_work.pk if maintenance_work else None,
           previous_sanitation_id=previous_sanitation.pk if previous_sanitation else None)
    return sanitation


@transaction.atomic
def check_sanitation(*, sanitation_id, employee, check_result):
    sanitation = get_object_or_404(Sanitation.objects.select_for_update(), pk=sanitation_id)
    if sanitation.checked_by_id is not None:
        raise BusinessError('SANITATION_CHECKED', ERRORS['SANITATION_CHECKED'])
    sanitation.checked_by = employee
    sanitation.check_result = check_result
    sanitation.ready_status = 'допущено' if check_result == 'удовлетворительно' else 'запрещено'
    sanitation.save(update_fields=('checked_by', 'check_result', 'ready_status'))

    downtime = Downtime.objects.select_for_update().filter(
        sanitation=sanitation, finished_at__isnull=True,
    ).first()
    if downtime is not None:
        finished_at = max(timezone.now(), downtime.started_at)
        downtime.finished_at = finished_at
        downtime.save(update_fields=('finished_at',))
        _audit(employee, 'downtime', downtime.pk, 'close', finished_at=finished_at,
               sanitation_id=sanitation.pk)

    _audit(employee, 'sanitation', sanitation.pk, 'check',
           check_result=check_result, ready_status=sanitation.ready_status)
    return sanitation
