import json
import uuid
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone

from config.api_errors import BusinessError
from core.models import AuditLog, Batch, BatchTransfer, Employee
from quality import releases as quality_releases
from quality.laboratory import evaluate_value
from quality.models import (
    BatchRelease, Measurement, Nonconformity, NonconformityBatch, TestReport,
)

from .models import StockOperation, StorageCheck, StorageLocation


MOSCOW = ZoneInfo('Europe/Moscow')

ERRORS = {
    'IDEMPOTENCY_CONFLICT': 'Этот ключ уже использован для другого запроса.',
    'TRANSFER_WRONG_DEPARTMENT': 'Акт передачи адресован другому складу.',
    'TRANSFER_ALREADY_RECEIVED': 'Приёмка по акту уже подтверждена.',
    'TRANSFER_NOT_RECEIVED': 'Сначала подтвердите приёмку по акту.',
    'TRANSFER_MISMATCH': 'Акт передачи относится к другой партии.',
    'INVALID_STATUS_TRANSITION': 'Операция недоступна в текущем состоянии партии.',
    'CHRONOLOGY_ERROR': 'Дата и время операции раньше предыдущего этапа.',
    'REPORT_REQUIRED': 'Для допуска нужен подписанный протокол испытаний.',
    'REPORT_MISMATCH': 'Протокол относится к другой партии.',
    'REPORT_NOT_SIGNED': 'Нужен подписанный итоговый протокол.',
    'REPORT_FAILED': 'Протокол не подтверждает соответствие партии.',
    'ADMISSION_REQUIRED': 'Нужен допуск партии к хранению.',
    'ALREADY_RECEIVED': 'Поступление по акту уже учтено.',
    'QUANTITY_EXCEEDS_ACT': 'Количество поступления превышает количество в акте.',
    'SHELF_LIFE_REQUIRED': 'Для номенклатуры не задан срок хранения.',
    'NO_UNPLACED_STOCK': 'У партии нет неразмещённого остатка.',
    'QUANTITY_EXCEEDS_REMAINDER': 'Количество превышает неразмещённый остаток партии.',
    'LOCATION_DEPARTMENT_MISMATCH': 'Место хранения относится к другому складу.',
    'LOCATION_ITEM_MISMATCH': 'В месте хранения уже находится другая номенклатура.',
    'LOCATION_UNIT_MISMATCH': 'Единица вместимости места не совпадает с единицей номенклатуры.',
    'CAPACITY_EXCEEDED': 'Количество превышает вместимость места хранения.',
    'BATCH_ON_HOLD': 'Выдача партии запрещена до снятия удержания.',
    'BATCH_UNFIT': 'Партия признана непригодной.',
    'BATCH_EXPIRED': 'Срок годности партии истёк.',
    'RELEASE_REQUIRED': 'Необходимо решение ОТК о выпуске.',
    'QUANTITY_EXCEEDS_BALANCE': 'Количество превышает остаток партии в месте хранения.',
    'SAME_LOCATION': 'Место-источник и место-получения совпадают.',
}

MOVEMENT_ERRORS = {
    'BATCH_ON_HOLD': ERRORS['BATCH_ON_HOLD'],
    'BATCH_UNFIT': ERRORS['BATCH_UNFIT'],
    'BATCH_EXPIRED': ERRORS['BATCH_EXPIRED'],
    'RELEASE_REQUIRED': ERRORS['RELEASE_REQUIRED'],
}


def _idempotency_event(employee, key, object_type, action, fingerprint):
    Employee.objects.select_for_update().get(pk=employee.pk)
    event = AuditLog.objects.filter(
        user_id=employee.user_id,
        object_type__in=('batch_transfer', 'storage_check', 'stock_operation', 'measurement'),
        action__in=(
            'receive', 'admission', 'receipt', 'placement', 'create', 'measurement',
            'storage_control',
        ),
        logged_at__gt=timezone.now() - timedelta(hours=24),
        changes__startswith='{"key": "' + str(key) + '"',
    ).order_by('-logged_at', '-id').first()
    if not event:
        return None
    changes = json.loads(event.changes)
    if (
        event.object_type != object_type
        or event.action != action
        or changes.get('fingerprint') != fingerprint
    ):
        raise BusinessError('IDEMPOTENCY_CONFLICT', ERRORS['IDEMPOTENCY_CONFLICT'])
    return event


def _changes(key, fingerprint, **data):
    return json.dumps({
        'key': str(key) if key else None,
        'fingerprint': fingerprint,
        **data,
    }, ensure_ascii=False, default=str)


def _report_is_positive(report, batch):
    if report.sample.batch_id != batch.pk:
        return False
    if report.status != TestReport.Status.SIGNED or report.checked_by_id is None:
        return False
    results = list(report.results.all())
    return (
        report.conclusion == 'соответствует'
        and bool(results)
        and all(result.is_compliant for result in results)
    )


def _latest_admission(batch):
    return StorageCheck.objects.select_related('test_report__sample').filter(
        batch=batch, check_type='admission',
    ).order_by('-checked_at', '-id').first()


def _require_admission(batch):
    check = _latest_admission(batch)
    if not check or check.decision != 'admitted' or not check.test_report_id:
        raise BusinessError('ADMISSION_REQUIRED', ERRORS['ADMISSION_REQUIRED'])
    if not _report_is_positive(check.test_report, batch):
        raise BusinessError('ADMISSION_REQUIRED', 'Допуск не подтверждён положительным протоколом.')
    return check


def _create_operation(prefix, **fields):
    operation = StockOperation.objects.create(
        op_no=f'~{uuid.uuid4().hex[:28]}', **fields,
    )
    operation.op_no = f'{prefix}-{operation.pk:06d}'
    operation.save(update_fields=['op_no'])
    return operation


def location_balance_rows(location_id):
    """Остатки по партиям в месте хранения по журналу операций."""
    balances = defaultdict(lambda: Decimal('0'))
    operations = StockOperation.objects.filter(
        Q(to_location_id=location_id) | Q(from_location_id=location_id),
    )
    for operation in operations:
        if operation.to_location_id == location_id and operation.op_type in ('placement', 'relocation'):
            balances[operation.batch_id] += operation.quantity
        if operation.from_location_id == location_id and operation.op_type in ('relocation', 'issue'):
            balances[operation.batch_id] -= operation.quantity
    return {batch_id: quantity for batch_id, quantity in balances.items() if quantity > 0}


def unplaced_quantity(batch_id):
    totals = {}
    for op_type in ('receipt', 'placement'):
        totals[op_type] = StockOperation.objects.filter(
            batch_id=batch_id, op_type=op_type,
        ).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
    return totals['receipt'] - totals['placement']


@transaction.atomic
def receive_transfer(*, transfer_id, employee, received_at, key=None, fingerprint=None):
    if key:
        event = _idempotency_event(employee, key, 'batch_transfer', 'receive', fingerprint)
        if event:
            return BatchTransfer.objects.select_related('batch__item').get(pk=event.object_id)

    transfer_row = get_object_or_404(BatchTransfer.objects.only('pk', 'batch_id'), pk=transfer_id)
    batch = get_object_or_404(
        Batch.objects.select_for_update().select_related('item'), pk=transfer_row.batch_id,
    )
    transfer = get_object_or_404(
        BatchTransfer.objects.select_for_update(), pk=transfer_id,
    )
    if transfer.to_department_id != employee.department_id:
        raise BusinessError('TRANSFER_WRONG_DEPARTMENT', ERRORS['TRANSFER_WRONG_DEPARTMENT'])
    if transfer.received_at is not None or transfer.received_by_id is not None:
        raise BusinessError('TRANSFER_ALREADY_RECEIVED', ERRORS['TRANSFER_ALREADY_RECEIVED'])
    if batch.status != 'transferred':
        raise BusinessError('INVALID_STATUS_TRANSITION', ERRORS['INVALID_STATUS_TRANSITION'])
    if received_at < transfer.transferred_at:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время приёмки не может быть раньше времени передачи по акту.')

    before = batch.status
    transfer.received_by = employee
    transfer.received_at = received_at
    transfer.save(update_fields=['received_by', 'received_at'])
    batch.status = 'on_control'
    batch.save(update_fields=['status'])
    transfer.batch = batch
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='batch_transfer',
        object_id=transfer.pk, action='receive', changes=_changes(
            key, fingerprint, batch_id=batch.pk, before=before, after=batch.status,
            received_by_id=employee.pk, received_at=received_at.isoformat(),
        ),
    )
    return transfer


@transaction.atomic
def register_admission_check(
    *, batch_id, employee, test_report=None, checked_at, decision, note=None, key=None, fingerprint=None,
):
    if key:
        event = _idempotency_event(employee, key, 'storage_check', 'admission', fingerprint)
        if event:
            return StorageCheck.objects.select_related('batch', 'test_report').get(pk=event.object_id)

    batch = get_object_or_404(
        Batch.objects.select_for_update().select_related('item'), pk=batch_id,
    )
    if batch.status != 'on_control':
        raise BusinessError('INVALID_STATUS_TRANSITION', ERRORS['INVALID_STATUS_TRANSITION'])

    received_at = BatchTransfer.objects.filter(
        batch=batch, received_at__isnull=False,
    ).order_by('-received_at').values_list('received_at', flat=True).first()
    if received_at and checked_at < received_at:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время проверки допуска не может быть раньше приёмки по акту.')

    if test_report is None:
        if decision == 'admitted':
            raise BusinessError('REPORT_REQUIRED', ERRORS['REPORT_REQUIRED'])
    else:
        if test_report.sample.batch_id != batch.pk:
            raise BusinessError('REPORT_MISMATCH', ERRORS['REPORT_MISMATCH'])
        if test_report.status != TestReport.Status.SIGNED or test_report.checked_by_id is None:
            raise BusinessError('REPORT_NOT_SIGNED', ERRORS['REPORT_NOT_SIGNED'])
        if decision == 'admitted' and not _report_is_positive(test_report, batch):
            raise BusinessError('REPORT_FAILED', ERRORS['REPORT_FAILED'])

    before = batch.status
    check = StorageCheck.objects.create(
        batch=batch, check_type='admission', checked_at=checked_at, checked_by=employee,
        test_report=test_report, conditions_ok=None, expiry_ok=None, decision=decision,
        nonconformity=None, note=note,
    )
    if decision == 'rejected':
        batch.status = 'rejected'
        batch.save(update_fields=['status'])
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='storage_check',
        object_id=check.pk, action='admission', changes=_changes(
            key, fingerprint, batch_id=batch.pk, before=before, after=batch.status,
            decision=decision, test_report_id=test_report.pk if test_report else None,
        ),
    )
    return check


@transaction.atomic
def register_receipt(*, batch_id, employee, transfer, quantity, op_at, key=None, fingerprint=None):
    if key:
        event = _idempotency_event(employee, key, 'stock_operation', 'receipt', fingerprint)
        if event:
            return StockOperation.objects.select_related('batch__item', 'transfer').get(pk=event.object_id)

    batch = get_object_or_404(
        Batch.objects.select_for_update().select_related('item'), pk=batch_id,
    )
    transfer = get_object_or_404(
        BatchTransfer.objects.select_for_update().select_related('batch', 'to_department'),
        pk=transfer.pk,
    )
    if transfer.batch_id != batch.pk:
        raise BusinessError('TRANSFER_MISMATCH', ERRORS['TRANSFER_MISMATCH'])
    if StockOperation.objects.filter(op_type='receipt', transfer=transfer).exists():
        raise BusinessError('ALREADY_RECEIVED', ERRORS['ALREADY_RECEIVED'])
    if batch.status != 'on_control':
        raise BusinessError('INVALID_STATUS_TRANSITION', ERRORS['INVALID_STATUS_TRANSITION'])
    check = _require_admission(batch)
    if transfer.received_at is None or transfer.received_by_id is None:
        raise BusinessError('TRANSFER_NOT_RECEIVED', ERRORS['TRANSFER_NOT_RECEIVED'])
    if quantity > transfer.quantity:
        raise BusinessError('QUANTITY_EXCEEDS_ACT', ERRORS['QUANTITY_EXCEEDS_ACT'])
    if op_at < check.checked_at or op_at < transfer.received_at:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время поступления не может быть раньше допуска партии.')

    shelf_life_days = batch.item.shelf_life_days
    if not shelf_life_days or shelf_life_days <= 0:
        raise BusinessError('SHELF_LIFE_REQUIRED', ERRORS['SHELF_LIFE_REQUIRED'])
    expiry_date = op_at.astimezone(MOSCOW).date() + timedelta(days=shelf_life_days)

    before = batch.status
    operation = _create_operation(
        'ПП', batch=batch, op_type='receipt', op_at=op_at, quantity=quantity,
        transfer=transfer, employee=employee,
    )
    batch.expiry_date = expiry_date
    batch.department = transfer.to_department
    batch.status = 'in_storage'
    batch.save(update_fields=['expiry_date', 'department', 'status'])
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='stock_operation',
        object_id=operation.pk, action='receipt', changes=_changes(
            key, fingerprint, batch_id=batch.pk, transfer_id=transfer.pk, quantity=quantity,
            op_at=op_at.isoformat(), before=before, after=batch.status,
            expiry_date=expiry_date.isoformat(), department_id=batch.department_id,
        ),
    )
    return operation


@transaction.atomic
def place_batch(*, batch_id, employee, to_location, quantity, op_at, key=None, fingerprint=None):
    if key:
        event = _idempotency_event(employee, key, 'stock_operation', 'placement', fingerprint)
        if event:
            return StockOperation.objects.select_related('batch__item', 'to_location').get(pk=event.object_id)

    batch = get_object_or_404(
        Batch.objects.select_for_update().select_related('item'), pk=batch_id,
    )
    location = get_object_or_404(StorageLocation.objects.select_for_update(), pk=to_location.pk)
    if batch.status != 'in_storage':
        raise BusinessError('INVALID_STATUS_TRANSITION', ERRORS['INVALID_STATUS_TRANSITION'])
    _require_admission(batch)
    unplaced = unplaced_quantity(batch.pk)
    if unplaced <= 0:
        raise BusinessError('NO_UNPLACED_STOCK', ERRORS['NO_UNPLACED_STOCK'])
    if quantity > unplaced:
        raise BusinessError('QUANTITY_EXCEEDS_REMAINDER', ERRORS['QUANTITY_EXCEEDS_REMAINDER'])
    if location.department_id != batch.department_id:
        raise BusinessError('LOCATION_DEPARTMENT_MISMATCH', ERRORS['LOCATION_DEPARTMENT_MISMATCH'])

    location_balances = location_balance_rows(location.pk)
    if location_balances:
        batch_ids = list(location_balances)
        occupied_items = set(
            Batch.objects.filter(pk__in=batch_ids).values_list('item_id', flat=True),
        )
        if any(item_id != batch.item_id for item_id in occupied_items):
            raise BusinessError('LOCATION_ITEM_MISMATCH', ERRORS['LOCATION_ITEM_MISMATCH'])

    current_total = sum(location_balances.values(), Decimal('0'))
    if location.capacity is not None:
        if location.capacity_unit and location.capacity_unit != batch.item.unit:
            raise BusinessError('LOCATION_UNIT_MISMATCH', ERRORS['LOCATION_UNIT_MISMATCH'])
        if current_total + quantity > location.capacity:
            raise BusinessError('CAPACITY_EXCEEDED', ERRORS['CAPACITY_EXCEEDED'])

    last_op_at = StockOperation.objects.filter(batch=batch).order_by('-op_at', '-id').values_list(
        'op_at', flat=True,
    ).first()
    if last_op_at and op_at < last_op_at:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время размещения не может быть раньше предыдущей операции.')

    operation = _create_operation(
        'РЗМ', batch=batch, op_type='placement', op_at=op_at, quantity=quantity,
        to_location=location, employee=employee,
    )
    location.status = 'occupied' if current_total + quantity > 0 else 'free'
    location.save(update_fields=['status'])
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='stock_operation',
        object_id=operation.pk, action='placement', changes=_changes(
            key, fingerprint, batch_id=batch.pk, location_id=location.pk, quantity=quantity,
            op_at=op_at.isoformat(), unplaced_before=unplaced,
        ),
    )
    return operation


def _number_text(value):
    return format(Decimal(value).normalize(), 'f')


def batch_balance_rows(batch_id):
    """Остатки партии по местам хранения без неразмещённого количества."""
    balances = defaultdict(lambda: Decimal('0'))
    operations = StockOperation.objects.filter(batch_id=batch_id).only(
        'op_type', 'from_location_id', 'to_location_id', 'quantity',
    )
    for operation in operations:
        if operation.to_location_id and operation.op_type in ('placement', 'relocation'):
            balances[operation.to_location_id] += operation.quantity
        if operation.from_location_id and operation.op_type in ('relocation', 'issue'):
            balances[operation.from_location_id] -= operation.quantity
    return {location_id: quantity for location_id, quantity in balances.items() if quantity > 0}


def filter_by_date_range(queryset, field, date_from=None, date_to=None):
    if date_from:
        start = datetime.combine(date_from, time.min, tzinfo=MOSCOW)
        queryset = queryset.filter(**{f'{field}__gte': start})
    if date_to:
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=MOSCOW)
        queryset = queryset.filter(**{f'{field}__lt': end})
    return queryset


def _measurement_description(indicator, value_num, location, low, high):
    value = _number_text(value_num)
    unit = indicator.unit or ''
    text = f'{indicator.name} {value}'
    if unit:
        text += f' {unit}'
    if low is not None and high is not None:
        text += f' при норме от {_number_text(low)} до {_number_text(high)}'
        if unit:
            text += f' {unit}'
    elif low is not None:
        text += f' при норме не менее {_number_text(low)}'
        if unit:
            text += f' {unit}'
    elif high is not None:
        text += f' при норме не более {_number_text(high)}'
        if unit:
            text += f' {unit}'
    return f'{text} ({location.code})'[:1000]


def _create_case(*, employee, detected_at, description, batch_ids=(), measurement=None):
    case = Nonconformity.objects.create(
        nc_no=f'~{uuid.uuid4().hex[:28]}', detected_at=detected_at, detected_by=employee,
        source='storage', measurement=measurement, description=description[:1000],
        status='signal',
    )
    year = detected_at.astimezone(MOSCOW).strftime('%y')
    number = case.pk
    nc_no = f'Н-{year}-{number:03d}'
    while Nonconformity.objects.filter(nc_no=nc_no).exists():
        number += 1
        nc_no = f'Н-{year}-{number:03d}'
    case.nc_no = nc_no
    case.save(update_fields=['nc_no'])
    ids = sorted(set(batch_ids))
    for batch_id in ids:
        NonconformityBatch.objects.create(nonconformity=case, batch_id=batch_id)
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='nonconformity',
        object_id=case.pk, action='signal', changes=json.dumps({
            'batch_ids': ids, 'measurement_id': measurement.pk if measurement else None,
        }, ensure_ascii=False),
    )
    return case


@transaction.atomic
def record_storage_measurement(
    *, location, employee, indicator, control_point, measured_at, value_num, note=None,
    key=None, fingerprint=None,
):
    if key:
        event = _idempotency_event(employee, key, 'measurement', 'measurement', fingerprint)
        if event:
            measurement = Measurement.objects.select_related('location', 'indicator').get(
                pk=event.object_id,
            )
            case = Nonconformity.objects.filter(measurement=measurement).order_by('-id').first()
            return measurement, case

    location = get_object_or_404(StorageLocation, pk=location.pk)
    if measured_at > timezone.now():
        raise BusinessError('CHRONOLOGY_ERROR', 'Дата и время замера не может быть позже текущего времени.')
    balances = location_balance_rows(location.pk)
    batches = list(Batch.objects.filter(pk__in=balances).select_related('item').order_by('id'))
    item_ids = {batch.item_id for batch in batches}
    if len(item_ids) > 1:
        raise BusinessError('LOCATION_ITEM_MISMATCH', ERRORS['LOCATION_ITEM_MISMATCH'])
    low = high = compliant = None
    if item_ids:
        low, high, compliant = evaluate_value(
            indicator=indicator, item_id=next(iter(item_ids)),
            control_point_id=control_point.pk, value_num=value_num,
        )
    measurement = Measurement.objects.create(
        indicator=indicator, measured_at=measured_at, value_num=value_num,
        batch=batches[0] if len(batches) == 1 else None, location=location,
        measured_by=employee, is_compliant=compliant, note=note,
    )
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='measurement',
        object_id=measurement.pk, action='measurement', changes=_changes(
            key, fingerprint, location_id=location.pk, indicator_id=indicator.pk,
            value_num=value_num, is_compliant=compliant,
        ),
    )
    case = None
    if compliant is False:
        case = _create_case(
            employee=employee, detected_at=measured_at,
            description=_measurement_description(indicator, value_num, location, low, high),
            batch_ids=balances.keys(), measurement=measurement,
        )
    return measurement, case


def _latest_storage_check(batch):
    return StorageCheck.objects.filter(
        batch=batch, check_type='storage_control',
    ).order_by('-checked_at', '-id').first()


def _conditions_ok(batch, checked_at):
    locations = batch_balance_rows(batch.pk)
    if not locations:
        return None
    latest = {}
    measurements = Measurement.objects.filter(
        location_id__in=locations, measured_at__lte=checked_at,
    ).order_by('measured_at', 'id')
    for measurement in measurements:
        latest[(measurement.location_id, measurement.indicator_id)] = measurement.is_compliant
    if not latest:
        return None
    if any(value is False for value in latest.values()):
        return False
    if all(value is True for value in latest.values()):
        return True
    return None


def _expiry_ok(batch, checked_at):
    if batch.expiry_date is None:
        return None
    return batch.expiry_date >= checked_at.astimezone(MOSCOW).date()


def _open_case(batch):
    return Nonconformity.objects.filter(
        nonconformitybatch__batch=batch,
    ).exclude(status='closed').order_by('-detected_at', '-id').first()


@transaction.atomic
def register_storage_control(
    *, batch_id, employee, checked_at, decision, note=None, key=None, fingerprint=None,
):
    if key:
        event = _idempotency_event(employee, key, 'storage_check', 'storage_control', fingerprint)
        if event:
            return StorageCheck.objects.select_related('batch', 'nonconformity').get(
                pk=event.object_id,
            )

    batch = get_object_or_404(
        Batch.objects.select_for_update().select_related('item'), pk=batch_id,
    )
    if batch.status not in ('in_storage', 'on_hold'):
        raise BusinessError('INVALID_STATUS_TRANSITION', ERRORS['INVALID_STATUS_TRANSITION'])
    if decision == 'hold' and batch.status == 'on_hold':
        raise BusinessError('BATCH_ON_HOLD', 'Партия уже удерживается.')
    last_check = _latest_storage_check(batch)
    last_operation = StockOperation.objects.filter(batch=batch).order_by('-op_at', '-id').first()
    if last_check and checked_at < last_check.checked_at:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время проверки не может быть раньше предыдущей проверки.')
    if last_operation and checked_at < last_operation.op_at:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время проверки не может быть раньше складской операции.')

    conditions_ok = _conditions_ok(batch, checked_at)
    expiry_ok = _expiry_ok(batch, checked_at)
    case = None
    if conditions_ok is False or expiry_ok is False:
        case = _open_case(batch)
        if case is None:
            parts = []
            if conditions_ok is False:
                parts.append('нарушение условий хранения')
            if expiry_ok is False:
                parts.append('истёк срок годности')
            case = _create_case(
                employee=employee, detected_at=checked_at,
                description=f'Партия {batch.batch_no}: ' + ', '.join(parts),
                batch_ids=[batch.pk],
            )

    before = batch.status
    check = StorageCheck.objects.create(
        batch=batch, check_type='storage_control', checked_at=checked_at,
        checked_by=employee, test_report=None, conditions_ok=conditions_ok,
        expiry_ok=expiry_ok, decision=decision, nonconformity=case, note=note,
    )
    if decision in ('hold', 'unfit'):
        batch.status = 'on_hold' if decision == 'hold' else 'unfit'
        batch.save(update_fields=['status'])
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='storage_check',
        object_id=check.pk, action='storage_control', changes=_changes(
            key, fingerprint, batch_id=batch.pk, before=before, after=batch.status,
            decision=decision, conditions_ok=conditions_ok, expiry_ok=expiry_ok,
            nonconformity_id=case.pk if case else None, resume_status=before,
        ),
    )
    return check


def _requires_release(batch):
    return batch.item.item_type in ('finished_product', 'product')


def movement_readiness(batch):
    last_check = _latest_storage_check(batch)
    decision = quality_releases.latest_decision(batch)
    reasons = []

    def add(code):
        if code not in reasons:
            reasons.append(code)

    if batch.status == 'on_hold' or (last_check and last_check.decision == 'hold'):
        add('BATCH_ON_HOLD')
    if batch.status == 'unfit' or (last_check and last_check.decision == 'unfit'):
        add('BATCH_UNFIT')
    if batch.status != 'in_storage':
        add('INVALID_STATUS_TRANSITION')
    today = timezone.localdate(timezone=MOSCOW)
    if (batch.expiry_date and batch.expiry_date < today) or (
        last_check and last_check.expiry_ok is False
    ):
        add('BATCH_EXPIRED')
    if _requires_release(batch):
        if decision is None:
            add('RELEASE_REQUIRED')
        else:
            status = quality_releases.release_status(batch, decision)
            if not status['is_released']:
                for reason in status['blocking_reasons']:
                    add(reason)
                add('RELEASE_REQUIRED')
    allowed = ['relocation', 'issue'] if not reasons else []
    return {
        'last_storage_check': last_check,
        'batch_release': decision,
        'reasons': reasons,
        'allowed_operations': allowed,
    }


def _movement_message(code):
    return MOVEMENT_ERRORS.get(code) or quality_releases.ERRORS.get(code) or ERRORS.get(code, code)


def _require_movement_ready(batch):
    state = movement_readiness(batch)
    if state['reasons']:
        code = state['reasons'][0]
        raise BusinessError(code, _movement_message(code))
    return state


@transaction.atomic
def relocate_batch(
    *, batch_id, employee, from_location, to_location, quantity, op_at, order_ref=None,
    key=None, fingerprint=None,
):
    if key:
        event = _idempotency_event(employee, key, 'stock_operation', 'create', fingerprint)
        if event:
            return StockOperation.objects.select_related(
                'batch', 'from_location', 'to_location',
            ).get(pk=event.object_id)

    batch = get_object_or_404(
        Batch.objects.select_for_update().select_related('item'), pk=batch_id,
    )
    locations = {
        location.pk: location for location in StorageLocation.objects.select_for_update().filter(
            pk__in=(from_location.pk, to_location.pk),
        )
    }
    source = locations.get(from_location.pk) or get_object_or_404(
        StorageLocation, pk=from_location.pk,
    )
    destination = locations.get(to_location.pk) or get_object_or_404(
        StorageLocation, pk=to_location.pk,
    )
    if source.pk == destination.pk:
        raise BusinessError('SAME_LOCATION', ERRORS['SAME_LOCATION'])
    _require_movement_ready(batch)

    available = location_balance_rows(source.pk).get(batch.pk, Decimal('0'))
    if quantity > available:
        raise BusinessError('QUANTITY_EXCEEDS_BALANCE', ERRORS['QUANTITY_EXCEEDS_BALANCE'])
    if destination.department_id != batch.department_id:
        raise BusinessError('LOCATION_DEPARTMENT_MISMATCH', ERRORS['LOCATION_DEPARTMENT_MISMATCH'])
    destination_balances = location_balance_rows(destination.pk)
    if destination_balances:
        items = set(
            Batch.objects.filter(pk__in=list(destination_balances))
            .values_list('item_id', flat=True),
        )
        if any(item_id != batch.item_id for item_id in items):
            raise BusinessError('LOCATION_ITEM_MISMATCH', ERRORS['LOCATION_ITEM_MISMATCH'])
    current_total = sum(destination_balances.values(), Decimal('0'))
    if destination.capacity is not None:
        if destination.capacity_unit and destination.capacity_unit != batch.item.unit:
            raise BusinessError('LOCATION_UNIT_MISMATCH', ERRORS['LOCATION_UNIT_MISMATCH'])
        if current_total + quantity > destination.capacity:
            raise BusinessError('CAPACITY_EXCEEDED', ERRORS['CAPACITY_EXCEEDED'])
    last_op_at = StockOperation.objects.filter(batch=batch).order_by('-op_at', '-id').values_list(
        'op_at', flat=True,
    ).first()
    if last_op_at and op_at < last_op_at:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время перемещения не может быть раньше предыдущей операции.')

    operation = _create_operation(
        'ПРМ', batch=batch, op_type='relocation', op_at=op_at, quantity=quantity,
        from_location=source, to_location=destination, order_ref=order_ref, employee=employee,
    )
    source.status = 'occupied' if location_balance_rows(source.pk) else 'free'
    source.save(update_fields=['status'])
    destination.status = 'occupied' if location_balance_rows(destination.pk) else 'free'
    destination.save(update_fields=['status'])
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='stock_operation',
        object_id=operation.pk, action='create', changes=_changes(
            key, fingerprint, op_type='relocation', batch_id=batch.pk,
            from_location_id=source.pk, to_location_id=destination.pk, quantity=quantity,
            order_ref=order_ref, op_at=op_at.isoformat(),
        ),
    )
    return operation


@transaction.atomic
def issue_batch(
    *, batch_id, employee, from_location, to_department, quantity, op_at, order_ref=None,
    key=None, fingerprint=None,
):
    if key:
        event = _idempotency_event(employee, key, 'stock_operation', 'create', fingerprint)
        if event:
            return StockOperation.objects.select_related(
                'batch', 'from_location', 'to_department',
            ).get(pk=event.object_id)

    batch = get_object_or_404(
        Batch.objects.select_for_update().select_related('item'), pk=batch_id,
    )
    source = get_object_or_404(StorageLocation.objects.select_for_update(), pk=from_location.pk)
    _require_movement_ready(batch)

    available = location_balance_rows(source.pk).get(batch.pk, Decimal('0'))
    if quantity > available:
        raise BusinessError('QUANTITY_EXCEEDS_BALANCE', ERRORS['QUANTITY_EXCEEDS_BALANCE'])
    last_op_at = StockOperation.objects.filter(batch=batch).order_by('-op_at', '-id').values_list(
        'op_at', flat=True,
    ).first()
    if last_op_at and op_at < last_op_at:
        raise BusinessError('CHRONOLOGY_ERROR', 'Время выдачи не может быть раньше предыдущей операции.')

    operation = _create_operation(
        'ВП', batch=batch, op_type='issue', op_at=op_at, quantity=quantity,
        from_location=source, to_department=to_department, order_ref=order_ref,
        employee=employee,
    )
    source.status = 'occupied' if location_balance_rows(source.pk) else 'free'
    source.save(update_fields=['status'])
    remaining_placed = sum(batch_balance_rows(batch.pk).values(), Decimal('0'))
    unplaced = max(unplaced_quantity(batch.pk), Decimal('0'))
    if remaining_placed + unplaced <= 0 and batch.status != 'issued':
        batch.status = 'issued'
        batch.save(update_fields=['status'])
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='stock_operation',
        object_id=operation.pk, action='create', changes=_changes(
            key, fingerprint, op_type='issue', batch_id=batch.pk,
            from_location_id=source.pk, to_department_id=to_department.pk, quantity=quantity,
            order_ref=order_ref, op_at=op_at.isoformat(),
        ),
    )
    return operation


def operation_audit_logs(operation_id):
    return AuditLog.objects.filter(
        object_type='stock_operation', object_id=operation_id,
    ).order_by('logged_at', 'id')


def latest_operation_audit(operation_id):
    return operation_audit_logs(operation_id).order_by('-logged_at', '-id').first()
