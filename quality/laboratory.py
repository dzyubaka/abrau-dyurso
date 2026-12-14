from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from config.api_errors import BusinessError
from core.models import AuditLog, Batch

from .models import IndicatorNorm, Measurement, TestReport


def evaluate_value(*, indicator, item_id, control_point_id, value_num):
    """Без однозначной числовой нормы замер остаётся без оценки."""
    if not indicator.unit:
        raise BusinessError('UNIT_REQUIRED', 'Укажите единицу измерения в справочнике показателей.')

    try:
        norm = IndicatorNorm.objects.get(
            indicator=indicator, item_id=item_id, control_point_id=control_point_id,
        )
    except (IndicatorNorm.DoesNotExist, IndicatorNorm.MultipleObjectsReturned):
        return None, None, None

    low, high = norm.min_value, norm.max_value
    if low is not None and high is not None and low > high:
        raise BusinessError('INVALID_NORM', 'Нижний предел нормы превышает верхний.')
    if low is None and high is None:
        return None, None, None
    compliant = (low is None or value_num >= low) and (high is None or value_num <= high)
    return low, high, compliant


def record_measurement(*, batch, control_point, indicator, value_num, measured_at, measured_by):
    _, _, compliant = evaluate_value(
        indicator=indicator, item_id=batch.item_id, control_point_id=control_point.pk,
        value_num=value_num,
    )
    return Measurement.objects.create(
        batch=batch, indicator=indicator, is_compliant=compliant,
        measured_by=measured_by, measured_at=measured_at, value_num=value_num,
    )


def _locked_draft(report_id):
    # Добавление результата и подпись должны блокировать одну и ту же строку.
    report = get_object_or_404(
        TestReport.objects.select_for_update(), pk=report_id, sample__batch__isnull=False,
    )
    if report.status != TestReport.Status.DRAFT:
        raise BusinessError('REPORT_NOT_DRAFT', 'Изменить можно только черновик протокола.')
    return report


@transaction.atomic
def add_result(*, report_id, indicator, value_num, employee):
    report = _locked_draft(report_id)
    if report.results.filter(indicator=indicator).exists():
        raise BusinessError('DUPLICATE_KEY', 'Для этого показателя уже есть результат.')

    sample = report.sample
    low, high, compliant = evaluate_value(
        indicator=indicator, item_id=sample.batch.item_id, control_point_id=sample.control_point_id,
        value_num=value_num,
    )
    if compliant is None:
        raise BusinessError('NORM_REQUIRED', 'Нужна одна числовая норма для продукции и точки контроля.')

    result = report.results.create(
        indicator=indicator, value_num=value_num, min_value=low, max_value=high, is_compliant=compliant,
    )
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='test_result',
        object_id=result.pk, action='add',
    )
    return result


@transaction.atomic
def sign_report(*, report_id, employee):
    report = _locked_draft(report_id)
    # Подпись и решение ОТК по одной партии должны выполняться последовательно.
    Batch.objects.select_for_update().get(pk=report.sample.batch_id)
    checks = list(report.results.values_list('is_compliant', flat=True))
    if not checks or None in checks:
        raise BusinessError('REPORT_INCOMPLETE', 'Для подписи нужны результаты с оценкой соответствия.')

    report.status = TestReport.Status.SIGNED
    report.conclusion = 'соответствует' if all(checks) else 'не соответствует'
    report.checked_by = employee
    report.save(update_fields=['status', 'conclusion', 'checked_by'])
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='test_report',
        object_id=report.pk, action='sign', changes=report.conclusion,
    )
    return report
