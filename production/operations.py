import json
import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from config.api_errors import BusinessError
from core.models import AuditLog, Batch, BatchLink, BatchTransfer, Employee, Equipment, Item
from maintenance.operations import equipment_readiness
from quality import laboratory, releases
from quality.models import IndicatorNorm, Measurement, Sanitation

from .models import (
    MaterialUsage, ProcessOperation, ProcessingCard, TechCard, TechCardMaterial,
)


ERRORS = {
    'INVALID_STATE': 'Операция недоступна в текущем состоянии карты или партии.',
    'EQUIPMENT_NOT_READY': 'Оборудование или ёмкость не готовы к работе.',
    'IDEMPOTENCY_CONFLICT': 'Ключ повторного запроса уже использован с другими данными.',
    'MEASUREMENT_REQUIRED': 'Для завершения брожения нужен хотя бы один контрольный замер.',
}

_IDEMPOTENT_TYPES = ('processing_card', 'process_operation', 'measurement', 'material_usage', 'batch_transfer')


def _number(prefix):
    return f'{prefix}-{uuid.uuid4().hex[:12].upper()}'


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


def _existing(employee, key, object_type, action, fingerprint, model):
    Employee.objects.select_for_update().get(pk=employee.pk)
    event = AuditLog.objects.filter(
        user_id=employee.user_id,
        object_type__in=_IDEMPOTENT_TYPES,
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


def _ready(equipment):
    readiness = equipment_readiness(equipment)
    if readiness['is_ready']:
        return
    reasons = readiness_reasons(readiness)
    raise BusinessError('EQUIPMENT_NOT_READY', f"{ERRORS['EQUIPMENT_NOT_READY']} Причины: {', '.join(reasons)}.")


def _check_operator(card, employee):
    if card.operator_id != employee.pk:
        raise BusinessError('OPERATOR_MISMATCH', 'Операцию может выполнить только назначенный оператор.')


def _check_time(started_at, *, not_before=None, finished_at=None):
    now = timezone.now()
    if started_at > now or (finished_at is not None and finished_at > now):
        raise BusinessError('CHRONOLOGY_ERROR', 'Время операции не может быть в будущем.')
    if not_before is not None and started_at < not_before:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время операции раньше предыдущего этапа.')
    if finished_at is not None and finished_at < started_at:
        raise ValidationError({'finished_at': 'Окончание не может быть раньше начала.'})


@transaction.atomic
def create_processing_card(*, employee, grape_batch, tech_card, tank, operator, key, fingerprint):
    existing = _existing(
        employee, key, 'processing_card', 'create', fingerprint, ProcessingCard,
    )
    if existing is not None:
        return existing

    grape_batch = Batch.objects.select_for_update().get(pk=grape_batch.pk)
    if grape_batch.status != 'accepted':
        raise BusinessError('INVALID_STATE', 'В переработку можно принять только партию со статусом accepted.')
    if ProcessingCard.objects.filter(grape_batch=grape_batch).exists():
        raise BusinessError('DUPLICATE_KEY', 'Для этой партии уже создана карта переработки.')

    tech_card = get_object_or_404(TechCard.objects.select_related('doc'), pk=tech_card.pk)
    if tech_card.item_id is not None and tech_card.item_id != grape_batch.item_id:
        raise ValidationError({'tech_card_id': 'Технологическая карта не подходит для номенклатуры партии.'})
    if tech_card.doc.status != 'active':
        raise BusinessError('INVALID_STATE', 'Технологическая карта ссылается на неактивный нормативный документ.')

    tank = get_object_or_404(Equipment, pk=tank.pk)
    if tank.equipment_type != 'tank':
        raise ValidationError({'tank_id': 'Выберите оборудование типа tank.'})
    operator = get_object_or_404(Employee, pk=operator.pk, is_active=True, user__is_active=True)
    if not operator.user.has_perm('production.register_crushing'):
        raise ValidationError({'operator_id': 'Назначенный оператор не имеет прав на операции П1.'})

    card = ProcessingCard.objects.create(
        card_no=_number('P1'), grape_batch=grape_batch, tech_card=tech_card,
        tank=tank, technologist=employee, operator=operator,
        created_at=timezone.now(), status='prepared',
    )
    _audit(
        employee, 'processing_card', card.pk, 'create', key=key, fingerprint=fingerprint,
        grape_batch_id=grape_batch.pk, tech_card_id=tech_card.pk,
        tank_id=tank.pk, operator_id=operator.pk, status=card.status,
    )
    return card


@transaction.atomic
def register_crushing(
    *, card_id, employee, equipment, started_at, finished_at,
    mash_item, mash_quantity, key, fingerprint,
):
    existing = _existing(
        employee, key, 'process_operation', 'crushing', fingerprint, ProcessOperation,
    )
    if existing is not None:
        return existing

    card = get_object_or_404(ProcessingCard.objects.select_for_update(), pk=card_id)
    _check_operator(card, employee)
    if card.status != 'prepared' or card.operations.filter(operation_type='crushing').exists():
        raise BusinessError('INVALID_STATE', ERRORS['INVALID_STATE'])
    grape_batch = Batch.objects.select_for_update().get(pk=card.grape_batch_id)
    if grape_batch.status != 'accepted':
        raise BusinessError('INVALID_STATE', 'Исходная партия винограда больше не доступна для переработки.')
    _check_time(started_at, not_before=card.created_at, finished_at=finished_at)

    crusher = get_object_or_404(Equipment.objects.select_for_update(), pk=equipment.pk)
    if crusher.equipment_type != 'crusher':
        raise ValidationError({'equipment_id': 'Выберите оборудование типа crusher.'})
    tank = Equipment.objects.select_for_update().get(pk=card.tank_id)
    _ready(crusher)
    _ready(tank)

    mash_item = get_object_or_404(Item, pk=mash_item.pk, is_active=True)
    if mash_quantity <= 0:
        raise ValidationError({'mash_quantity': 'Количество мезги должно быть больше нуля.'})

    operation = ProcessOperation.objects.create(
        card=card, operation_type='crushing', equipment=crusher,
        started_at=started_at, finished_at=finished_at, operator=employee,
    )
    mash_batch = Batch.objects.create(
        batch_no=_number('MASH'), item=mash_item, quantity=mash_quantity,
        harvest_year=grape_batch.harvest_year, created_at=finished_at,
        equipment=tank, department=tank.department, status='mash',
    )
    BatchLink.objects.create(
        source_batch=grape_batch, result_batch=mash_batch,
        operation=operation, quantity=grape_batch.quantity,
    )
    grape_batch.status = 'processed'
    grape_batch.save(update_fields=('status',))
    card.status = 'crushed'
    card.save(update_fields=('status',))
    _audit(
        employee, 'process_operation', operation.pk, 'crushing', key=key,
        fingerprint=fingerprint, card_id=card.pk, equipment_id=crusher.pk,
        mash_batch_id=mash_batch.pk, mash_quantity=mash_quantity,
    )
    return operation


def _validate_materials(card, materials):
    norms = {}
    for norm in TechCardMaterial.objects.filter(tech_card=card.tech_card):
        norms[norm.item_id] = norms.get(norm.item_id, Decimal('0')) + norm.rate
    totals = {
        row['item_id']: row['total']
        for row in MaterialUsage.objects.filter(operation__card=card).values('item_id').annotate(
            total=Sum('quantity'),
        )
    }
    material_batches = {}
    for row in materials:
        material_batches[row['material_batch'].pk] = row['material_batch']
    locked_batches = {
        batch.pk: batch
        for batch in Batch.objects.select_for_update().filter(pk__in=sorted(material_batches)).order_by('pk')
    }

    for index, row in enumerate(materials):
        item = row['item']
        batch = locked_batches[row['material_batch'].pk]
        row['material_batch'] = batch
        quantity = row['quantity']
        if batch.item_id != item.pk:
            raise ValidationError({f'materials[{index}].material_batch_id': 'Партия относится к другой номенклатуре.'})
        if batch.status not in ('accepted', 'in_storage', 'produced', 'transferred'):
            raise BusinessError('INVALID_STATE', f'Партия материала {batch.batch_no} недоступна для расхода.')
        if item.pk not in norms:
            raise ValidationError({f'materials[{index}].item_id': 'Материал отсутствует в выбранной техкарте.'})
        totals[item.pk] = totals.get(item.pk, Decimal('0')) + quantity

    if totals:
        if card.grape_batch.item.unit == 'кг':
            grape_tonnes = card.grape_batch.quantity / Decimal('1000')
        elif card.grape_batch.item.unit == 'т':
            grape_tonnes = card.grape_batch.quantity
        else:
            raise ValidationError({'materials': 'Для расчёта нормы техкарты масса винограда должна быть в кг или т.'})
    for item_id, quantity in totals.items():
        maximum = norms[item_id] * grape_tonnes
        if quantity > maximum:
            raise ValidationError({'materials': f'Расход материала {item_id} превышает норму техкарты ({maximum}).'})

    for batch in locked_batches.values():
        used = MaterialUsage.objects.filter(material_batch=batch).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
        available = batch.quantity - used
        requested = sum(
            (row['quantity'] for row in materials if row['material_batch'].pk == batch.pk),
            Decimal('0'),
        )
        if requested > available:
            raise BusinessError('INSUFFICIENT_MATERIAL', f'Недостаточный остаток материала в партии {batch.batch_no}.')


@transaction.atomic
def start_fermentation(*, card_id, employee, mash_batch, started_at, materials, key, fingerprint):
    existing = _existing(
        employee, key, 'process_operation', 'fermentation_start', fingerprint, ProcessOperation,
    )
    if existing is not None:
        return existing

    card = get_object_or_404(ProcessingCard.objects.select_for_update(), pk=card_id)
    _check_operator(card, employee)
    if card.status != 'crushed' or card.operations.filter(operation_type='fermentation').exists():
        raise BusinessError('INVALID_STATE', ERRORS['INVALID_STATE'])
    mash_link = get_object_or_404(
        BatchLink.objects.select_related('result_batch').filter(
            source_batch=card.grape_batch, operation__card=card, operation__operation_type='crushing',
        ),
    )
    mash_batch = Batch.objects.select_for_update().get(pk=mash_batch.pk)
    if mash_batch.pk != mash_link.result_batch_id:
        raise ValidationError({'mash_batch_id': 'Партия мезги не относится к этой карте переработки.'})
    if mash_batch.status != 'mash':
        raise BusinessError('INVALID_STATE', 'Партия мезги уже передана на следующий этап.')
    crushing = get_object_or_404(card.operations, operation_type='crushing')
    _check_time(started_at, not_before=crushing.finished_at)
    tank = Equipment.objects.select_for_update().get(pk=card.tank_id)
    _ready(tank)
    _validate_materials(card, materials)

    operation = ProcessOperation.objects.create(
        card=card, operation_type='fermentation', equipment=tank,
        started_at=started_at, operator=employee,
    )
    usage = [
        MaterialUsage.objects.create(
            operation=operation, item=row['item'], material_batch=row['material_batch'],
            quantity=row['quantity'],
        ) for row in materials
    ]
    mash_batch.status = 'fermenting'
    mash_batch.save(update_fields=('status',))
    card.status = 'fermenting'
    card.save(update_fields=('status',))
    _audit(
        employee, 'process_operation', operation.pk, 'fermentation_start',
        key=key, fingerprint=fingerprint, card_id=card.pk, mash_batch_id=mash_batch.pk,
        started_at=started_at, material_usage_ids=[row.pk for row in usage],
    )
    return operation


@transaction.atomic
def register_material_usage(*, card_id, employee, item, material_batch, quantity, key, fingerprint):
    existing = _existing(
        employee, key, 'material_usage', 'add', fingerprint, MaterialUsage,
    )
    if existing is not None:
        return existing

    card = get_object_or_404(ProcessingCard.objects.select_for_update(), pk=card_id)
    _check_operator(card, employee)
    if card.status != 'fermenting':
        raise BusinessError('INVALID_STATE', 'Дополнительный расход доступен только во время брожения.')
    fermentation = get_object_or_404(card.operations, operation_type='fermentation')
    _validate_materials(card, [{
        'item': item, 'material_batch': material_batch, 'quantity': quantity,
    }])
    usage = MaterialUsage.objects.create(
        operation=fermentation, item=item, material_batch=material_batch, quantity=quantity,
    )
    _audit(
        employee, 'material_usage', usage.pk, 'add', key=key, fingerprint=fingerprint,
        card_id=card.pk, operation_id=fermentation.pk, item_id=item.pk,
        material_batch_id=material_batch.pk, quantity=quantity,
    )
    return usage


@transaction.atomic
def register_fermentation_measurement(
    *, card_id, employee, indicator, control_point, measured_at, value_num, key, fingerprint,
):
    existing = _existing(
        employee, key, 'measurement', 'ferm_measure', fingerprint, Measurement,
    )
    if existing is not None:
        return existing

    card = get_object_or_404(ProcessingCard.objects.select_for_update(), pk=card_id)
    if card.status != 'fermenting':
        raise BusinessError('INVALID_STATE', 'Замер доступен только во время брожения.')
    fermentation = get_object_or_404(card.operations, operation_type='fermentation')
    mash_link = get_object_or_404(
        BatchLink.objects.filter(
            source_batch=card.grape_batch, operation__card=card, operation__operation_type='crushing',
        ),
    )
    mash_batch = Batch.objects.select_for_update().get(pk=mash_link.result_batch_id)
    if mash_batch.status != 'fermenting':
        raise BusinessError('INVALID_STATE', 'Контрольный замер доступен только для партии в брожении.')
    if control_point.process_code != '1.3':
        raise ValidationError({'control_point_id': 'Выберите точку контроля процесса 1.3.'})
    if measured_at < fermentation.started_at or measured_at > timezone.now():
        raise BusinessError('CHRONOLOGY_ERROR', 'Время замера должно быть в периоде брожения и не в будущем.')
    latest = Measurement.objects.filter(batch=mash_batch).order_by('-measured_at', '-id').first()
    if latest and measured_at < latest.measured_at:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время замера раньше предыдущего замера.')

    _, _, compliant = laboratory.evaluate_value(
        indicator=indicator, item_id=mash_batch.item_id,
        control_point_id=control_point.pk, value_num=value_num,
    )
    measurement = Measurement.objects.create(
        indicator=indicator, measured_at=measured_at, value_num=value_num,
        batch=mash_batch, equipment=card.tank, measured_by=employee,
        is_compliant=compliant,
    )
    _audit(
        employee, 'measurement', measurement.pk, 'ferm_measure',
        key=key, fingerprint=fingerprint, card_id=card.pk,
        batch_id=mash_batch.pk, indicator_id=indicator.pk,
        control_point_id=control_point.pk, value_num=value_num, is_compliant=compliant,
    )
    if compliant is False:
        releases.register_case(
            batch_id=mash_batch.pk, employee=employee, source='production',
            measurement=measurement,
            description=(
                f'Отклонение при брожении: показатель «{indicator.name}» '
                f'не соответствует норме в точке «{control_point.name}».'
            ),
        )
    return measurement


@transaction.atomic
def finish_fermentation(*, card_id, employee, finished_at, key, fingerprint):
    existing = _existing(
        employee, key, 'process_operation', 'fermentation_finish', fingerprint, ProcessOperation,
    )
    if existing is not None:
        return existing

    card = get_object_or_404(ProcessingCard.objects.select_for_update(), pk=card_id)
    _check_operator(card, employee)
    if card.status != 'fermenting':
        raise BusinessError('INVALID_STATE', ERRORS['INVALID_STATE'])
    operation = get_object_or_404(card.operations.select_for_update(), operation_type='fermentation')
    if operation.finished_at is not None:
        raise BusinessError('INVALID_STATE', 'Брожение уже завершено.')
    mash_link = get_object_or_404(
        BatchLink.objects.filter(
            source_batch=card.grape_batch, operation__card=card, operation__operation_type='crushing',
        ),
    )
    mash_batch = Batch.objects.select_for_update().get(pk=mash_link.result_batch_id)
    if mash_batch.status != 'fermenting':
        raise BusinessError('INVALID_STATE', 'Партия мезги не находится в состоянии брожения.')
    latest = Measurement.objects.filter(batch=mash_batch).order_by('-measured_at', '-id').first()
    if latest is None:
        raise BusinessError('MEASUREMENT_REQUIRED', ERRORS['MEASUREMENT_REQUIRED'])
    _check_time(finished_at, not_before=max(operation.started_at, latest.measured_at))

    operation.finished_at = finished_at
    operation.save(update_fields=('finished_at',))
    mash_batch.status = 'fermented'
    mash_batch.save(update_fields=('status',))
    card.status = 'fermented'
    card.save(update_fields=('status',))
    _audit(
        employee, 'process_operation', operation.pk, 'fermentation_finish',
        key=key, fingerprint=fingerprint, card_id=card.pk,
        mash_batch_id=mash_batch.pk, finished_at=finished_at,
    )
    return operation


def fermentation_batch(card):
    return get_object_or_404(
        Batch.objects.select_related('item', 'equipment'),
        incoming_links__source_batch=card.grape_batch,
        incoming_links__operation__card=card,
        incoming_links__operation__operation_type='crushing',
    )


def control_plan(card):
    mash_batch = fermentation_batch(card)
    norms = (
        # Control points are explicitly marked with process code 1.3.
        IndicatorNorm.objects.filter(
            item_id=mash_batch.item_id, control_point__process_code='1.3',
        ).filter(Q(min_value__isnull=False) | Q(max_value__isnull=False))
        .select_related('control_point', 'indicator')
        .order_by('control_point__code', 'indicator__code', 'id')
    )
    return norms


def readiness_reasons(readiness):
    return [
        code for field, code in (
            ('open_request', 'OPEN_REPAIR_REQUEST'),
            ('active_work', 'MAINTENANCE_WORK_ACTIVE'),
            ('open_downtime', 'DOWNTIME_OPEN'),
            ('calibration_due', 'CALIBRATION_DUE'),
            ('sanitation_pending', 'SANITATION_PENDING'),
            ('sanitation_blocked', 'SANITATION_BLOCKED'),
            ('equipment_status_blocked', 'EQUIPMENT_STATUS_BLOCKED'),
        ) if readiness[field]
    ]


def latest_sanitation(equipment):
    return Sanitation.objects.filter(
        Q(equipment=equipment) | Q(equipment__isnull=True, department_id=equipment.department_id),
    ).select_related('operator', 'checked_by').order_by('-performed_at', '-id').first()


PRESSING_ERRORS = {
    'PRESS_CRITERIA_REQUIRED': 'В технологической карте не указаны критерии разрешения прессования.',
    'MEASUREMENTS_INCOMPLETE': 'Не выполнены все обязательные контрольные замеры брожения.',
    'MEASUREMENT_FAILED': 'Последний контрольный замер содержит отрицательный результат.',
    'POMACE_QUALITY_FAILED': 'Выжимка не прошла обязательный контроль качества.',
    'TRANSFER_ALREADY_EXISTS': 'Для партии выжимки уже оформлен акт передачи.',
    'TRANSFER_QUANTITY_MISMATCH': 'Передать можно только всю партию выжимки.',
    'DEPARTMENT_MISMATCH': 'Подразделение отправителя должно совпадать с участком прессования.',
    'RECIPIENT_MISMATCH': 'Подтвердить получение может сотрудник подразделения-получателя.',
}


def _pressing_measurement_reasons(card, mash_batch):
    required = {(norm.control_point_id, norm.indicator_id) for norm in control_plan(card)}
    if not required:
        return ['NORM_REQUIRED']

    measurements = {
        measurement.pk: measurement
        for measurement in Measurement.objects.filter(batch=mash_batch).order_by('-measured_at', '-id')
    }
    events = AuditLog.objects.filter(
        object_type='measurement', action='ferm_measure',
        object_id__in=measurements,
    ).order_by('-logged_at', '-id')
    latest = {}
    for event in events:
        try:
            changes = json.loads(event.changes or '{}')
        except (TypeError, ValueError):
            continue
        if changes.get('card_id') != card.pk:
            continue
        pair = (changes.get('control_point_id'), changes.get('indicator_id'))
        if pair not in required or pair in latest:
            continue
        measurement = measurements.get(event.object_id)
        if measurement is not None:
            latest[pair] = measurement

    reasons = []
    if any(pair not in latest for pair in required):
        reasons.append('MEASUREMENTS_INCOMPLETE')
    elif any(latest[pair].is_compliant is not True for pair in required):
        reasons.append('MEASUREMENT_FAILED')
    return reasons


def _pressing_readiness(card, mash_batch):
    reasons = []
    if not (card.tech_card.press_criteria or '').strip():
        reasons.append('PRESS_CRITERIA_REQUIRED')
    reasons.extend(_pressing_measurement_reasons(card, mash_batch))
    quality_check = releases.release_check(
        mash_batch, releases.latest_decision(mash_batch),
        allowed_statuses=releases.ACTIVE_STATUSES | {'fermented'},
    )
    reasons.extend(reason for reason in quality_check['blocking_reasons'] if reason not in reasons)
    return {
        'batch': mash_batch,
        'test_reports': quality_check['test_reports'],
        'ready': not reasons,
        'reasons': reasons,
    }


@transaction.atomic
def authorize_pressing(*, card_id, employee, key, fingerprint):
    existing = _existing(
        employee, key, 'processing_card', 'press_authorization', fingerprint, ProcessingCard,
    )
    if existing is not None:
        return existing

    card = get_object_or_404(
        ProcessingCard.objects.select_for_update().select_related('tech_card'), pk=card_id,
    )
    if card.technologist_id != employee.pk:
        raise BusinessError('TECHNOLOGIST_MISMATCH', 'Разрешить прессование может только технолог карты.')
    if card.status != 'fermented' or card.press_allowed_at is not None:
        raise BusinessError('INVALID_STATE', 'Разрешение доступно только для завершённого брожения.')
    mash_batch = Batch.objects.select_for_update().get(pk=fermentation_batch(card).pk)
    readiness = _pressing_readiness(card, mash_batch)
    if not readiness['ready']:
        code = readiness['reasons'][0]
        message = PRESSING_ERRORS.get(code, releases.ERRORS.get(code, 'Партия не готова к прессованию.'))
        raise BusinessError(code, message)

    now = timezone.now()
    card.press_allowed_at = now
    card.press_allowed_by = employee
    card.status = 'press_allowed'
    card.save(update_fields=('press_allowed_at', 'press_allowed_by', 'status'))
    _audit(
        employee, 'processing_card', card.pk, 'press_authorization',
        key=key, fingerprint=fingerprint, status=card.status,
        mash_batch_id=mash_batch.pk, press_criteria=card.tech_card.press_criteria,
    )
    return card


@transaction.atomic
def register_pressing(
    *, card_id, employee, equipment, started_at, finished_at,
    wine_item, wine_quantity, wine_equipment, pomace_item, pomace_quantity,
    key, fingerprint,
):
    existing = _existing(
        employee, key, 'process_operation', 'pressing', fingerprint, ProcessOperation,
    )
    if existing is not None:
        return existing

    card = get_object_or_404(
        ProcessingCard.objects.select_for_update().select_related('tech_card'), pk=card_id,
    )
    _check_operator(card, employee)
    if card.status != 'press_allowed' or card.press_allowed_at is None:
        raise BusinessError('INVALID_STATE', 'Прессование доступно только после разрешения технолога.')

    mash_batch = Batch.objects.select_for_update().get(pk=fermentation_batch(card).pk)
    if mash_batch.status != 'fermented':
        raise BusinessError('INVALID_STATE', 'Партия мезги не готова к прессованию.')
    readiness = _pressing_readiness(card, mash_batch)
    if not readiness['ready']:
        code = readiness['reasons'][0]
        message = PRESSING_ERRORS.get(code, releases.ERRORS.get(code, 'Партия не готова к прессованию.'))
        raise BusinessError(code, message)

    fermentation = get_object_or_404(card.operations.select_for_update(), operation_type='fermentation')
    if fermentation.finished_at is None:
        raise BusinessError('INVALID_STATE', 'Сначала завершите брожение.')
    _check_time(started_at, not_before=fermentation.finished_at, finished_at=finished_at)

    press = get_object_or_404(Equipment.objects.select_for_update(), pk=equipment.pk)
    if press.equipment_type != 'press':
        raise ValidationError({'equipment_id': 'Выберите оборудование типа press.'})
    wine_tank = get_object_or_404(Equipment.objects.select_for_update(), pk=wine_equipment.pk)
    if wine_tank.equipment_type != 'tank':
        raise ValidationError({'wine_equipment_id': 'Выберите ёмкость типа tank.'})
    _ready(press)
    _ready(wine_tank)

    wine_item = get_object_or_404(Item, pk=wine_item.pk, is_active=True)
    pomace_item = get_object_or_404(Item, pk=pomace_item.pk, is_active=True)
    if wine_item.pk == pomace_item.pk:
        raise ValidationError({'pomace_item_id': 'Для виноматериала и выжимки выберите разные номенклатуры.'})
    if wine_quantity <= 0:
        raise ValidationError({'wine_quantity': 'Количество должно быть больше нуля.'})
    if pomace_quantity <= 0:
        raise ValidationError({'pomace_quantity': 'Количество должно быть больше нуля.'})

    operation = ProcessOperation.objects.create(
        card=card, operation_type='pressing', equipment=press,
        started_at=started_at, finished_at=finished_at, operator=employee,
        act_no=_number('PRESS'),
    )
    wine_batch = Batch.objects.create(
        batch_no=_number('WINE'), item=wine_item, quantity=wine_quantity,
        harvest_year=mash_batch.harvest_year, created_at=finished_at,
        equipment=wine_tank, department=wine_tank.department, status='produced',
    )
    pomace_batch = Batch.objects.create(
        batch_no=_number('POMACE'), item=pomace_item, quantity=pomace_quantity,
        harvest_year=mash_batch.harvest_year, created_at=finished_at,
        department=press.department, status='produced',
    )
    links = [
        BatchLink.objects.create(
            source_batch=mash_batch, result_batch=batch,
            operation=operation, quantity=mash_batch.quantity,
        )
        for batch in (wine_batch, pomace_batch)
    ]
    mash_batch.status = 'processed'
    mash_batch.save(update_fields=('status',))
    card.status = 'pressed'
    card.save(update_fields=('status',))
    _audit(
        employee, 'process_operation', operation.pk, 'pressing',
        key=key, fingerprint=fingerprint, card_id=card.pk,
        mash_batch_id=mash_batch.pk, wine_batch_id=wine_batch.pk,
        pomace_batch_id=pomace_batch.pk, batch_link_ids=[link.pk for link in links],
        press_id=press.pk, wine_equipment_id=wine_tank.pk,
        wine_quantity=wine_quantity, pomace_quantity=pomace_quantity,
    )
    return operation


def pomace_batch(card):
    operation = get_object_or_404(card.operations, operation_type='pressing')
    event = AuditLog.objects.filter(
        object_type='process_operation', object_id=operation.pk, action='pressing',
    ).order_by('-logged_at', '-id').first()
    if event is None:
        raise BusinessError('AUDIT_HISTORY_REQUIRED', 'Не удалось определить партию выжимки по журналу прессования.')
    try:
        batch_id = json.loads(event.changes or '{}')['pomace_batch_id']
    except (KeyError, TypeError, ValueError):
        raise BusinessError('AUDIT_HISTORY_REQUIRED', 'Не удалось определить партию выжимки по журналу прессования.')
    return get_object_or_404(Batch.objects.select_related('item', 'department'), pk=batch_id)


def pomace_quality(card):
    batch = pomace_batch(card)
    check = releases.release_check(
        batch, releases.latest_decision(batch),
        allowed_statuses=releases.ACTIVE_STATUSES | {'transfer_pending'},
    )
    reports = releases.signed_reports_for_batch(batch)
    return {
        'batch_id': batch.pk,
        'test_reports': [
            {'test_report': report, 'test_results': report.results.all()}
            for report in reports
        ],
        'ready': check['can_release'],
        'reasons': check['blocking_reasons'],
    }


def pressing_result(card):
    operation = get_object_or_404(card.operations, operation_type='pressing')
    links = list(
        BatchLink.objects.filter(operation=operation).select_related(
            'source_batch', 'result_batch',
        ).order_by('id')
    )
    pomace = pomace_batch(card)
    wine = next(link.result_batch for link in links if link.result_batch_id != pomace.pk)
    return {
        'process_operation': operation,
        'wine_batch': wine,
        'pomace_batch': pomace,
        'batch_links': links,
        'processing_card': card,
    }


@transaction.atomic
def create_pomace_transfer(
    *, card_id, employee, batch, quantity, from_department, to_department,
    transferred_at, key, fingerprint,
):
    existing = _existing(
        employee, key, 'batch_transfer', 'create_pomace_transfer', fingerprint, BatchTransfer,
    )
    if existing is not None:
        return existing

    card = get_object_or_404(ProcessingCard.objects.select_for_update(), pk=card_id)
    _check_operator(card, employee)
    if card.status != 'pressed':
        raise BusinessError('INVALID_STATE', 'Передача выжимки доступна после прессования.')
    pomace = Batch.objects.select_for_update().get(pk=pomace_batch(card).pk)
    if pomace.status != 'produced':
        raise BusinessError('INVALID_STATE', 'Партия выжимки уже передана или недоступна.')
    if BatchTransfer.objects.filter(batch=pomace).exists():
        raise BusinessError('TRANSFER_ALREADY_EXISTS', PRESSING_ERRORS['TRANSFER_ALREADY_EXISTS'])
    if batch.pk != pomace.pk:
        raise ValidationError({'batch_id': 'Укажите партию выжимки этой карты переработки.'})
    if quantity != pomace.quantity:
        raise BusinessError('TRANSFER_QUANTITY_MISMATCH', PRESSING_ERRORS['TRANSFER_QUANTITY_MISMATCH'])
    if from_department.pk != pomace.department_id:
        raise BusinessError('DEPARTMENT_MISMATCH', PRESSING_ERRORS['DEPARTMENT_MISMATCH'])
    if to_department.pk == from_department.pk:
        raise ValidationError({'to_department_id': 'Подразделение-получатель должно отличаться от отправителя.'})
    pressing = get_object_or_404(card.operations, operation_type='pressing')
    _check_time(transferred_at, not_before=pressing.finished_at)

    quality = pomace_quality(card)
    if not quality['ready']:
        raise BusinessError(
            'POMACE_QUALITY_FAILED',
            f"{PRESSING_ERRORS['POMACE_QUALITY_FAILED']} Причины: {', '.join(quality['reasons'])}.",
        )

    transfer = BatchTransfer.objects.create(
        act_no=_number('POM'), batch=pomace, quantity=quantity,
        from_department=from_department, to_department=to_department,
        transferred_at=transferred_at, transferred_by=employee,
    )
    pomace.status = 'transfer_pending'
    pomace.save(update_fields=('status',))
    card.status = 'transfer_pending'
    card.save(update_fields=('status',))
    _audit(
        employee, 'batch_transfer', transfer.pk, 'create_pomace_transfer',
        key=key, fingerprint=fingerprint, card_id=card.pk, batch_id=pomace.pk,
        from_department_id=from_department.pk, to_department_id=to_department.pk,
    )
    return transfer


@transaction.atomic
def confirm_pomace_transfer(
    *, card_id, transfer_id, employee, received_at, key, fingerprint,
):
    existing = _existing(
        employee, key, 'batch_transfer', 'confirm_pomace_transfer', fingerprint, BatchTransfer,
    )
    if existing is not None:
        return existing

    card = get_object_or_404(ProcessingCard.objects.select_for_update(), pk=card_id)
    transfer = get_object_or_404(
        BatchTransfer.objects.select_for_update().select_related('batch', 'to_department'),
        pk=transfer_id,
        batch__incoming_links__operation__card=card,
        batch__incoming_links__operation__operation_type='pressing',
    )
    if card.status != 'transfer_pending' or transfer.received_at is not None:
        raise BusinessError('INVALID_STATE', 'Акт уже подтверждён или недоступен.')
    batch = Batch.objects.select_for_update().get(pk=transfer.batch_id)
    if batch.status != 'transfer_pending':
        raise BusinessError('INVALID_STATE', 'Партия выжимки не ожидает подтверждения.')
    if employee.department_id != transfer.to_department_id:
        raise BusinessError('RECIPIENT_MISMATCH', PRESSING_ERRORS['RECIPIENT_MISMATCH'])
    _check_time(received_at, not_before=transfer.transferred_at)

    transfer.received_by = employee
    transfer.received_at = received_at
    transfer.save(update_fields=('received_by', 'received_at'))
    batch.status = 'transferred'
    batch.save(update_fields=('status',))
    transfer.batch = batch
    card.status = 'transferred'
    card.save(update_fields=('status',))
    _audit(
        employee, 'batch_transfer', transfer.pk, 'confirm_pomace_transfer',
        key=key, fingerprint=fingerprint, card_id=card.pk, batch_id=batch.pk,
        received_at=received_at, status=card.status,
    )
    return transfer
