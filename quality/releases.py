import json
from collections import defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import F, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone

from config.api_errors import BusinessError
from core.models import AuditLog, Batch, Employee

from .models import (
    BatchRelease, IndicatorNorm, Nonconformity, NonconformityBatch, TestReport,
)


REPORT_VALID_DAYS = 7
MOSCOW = ZoneInfo('Europe/Moscow')
ACTIVE_STATUSES = {'produced', 'transferred', 'on_control', 'in_storage', 'on_hold'}


def cases_for_batch(batch_id):
    return Nonconformity.objects.filter(nonconformitybatch__batch_id=batch_id).annotate(
        batch_id=F('nonconformitybatch__batch_id'),
    ).order_by('-detected_at', '-id')


@transaction.atomic
def register_case(*, batch_id, employee, **fields):
    batch = get_object_or_404(Batch.objects.select_for_update(), pk=batch_id)
    now = timezone.now()
    case = Nonconformity.objects.create(
        **fields, detected_by=employee, detected_at=now, status='signal',
    )
    NonconformityBatch.objects.create(nonconformity=case, batch=batch)
    case.batch_id = batch.pk
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=now, object_type='nonconformity',
        object_id=case.pk, action='signal', changes=f'batch_id={batch.pk}',
    )
    return case


def latest_decision(batch):
    return BatchRelease.objects.filter(batch=batch).order_by('-decided_at', '-id').first()


ERRORS = {
    'NONCONFORMITY_OPEN': 'У партии есть открытое несоответствие.',
    'BATCH_ON_HOLD': 'Сначала снимите удержание партии.',
    'INVALID_STATUS_TRANSITION': 'Операция недоступна в текущем состоянии партии.',
    'NORM_REQUIRED': 'Не определён комплект обязательных показателей.',
    'REPORT_REQUIRED': 'Нет обязательного подписанного протокола.',
    'REPORT_INCOMPLETE': 'В протоколе нет всех обязательных результатов.',
    'REPORT_FAILED': 'Последний протокол содержит отрицательный результат.',
    'REPORT_EXPIRED': 'Проверьте дату испытания и срок актуальности протокола.',
    'RECHECK_REQUIRED': 'Требуется повторная проверка партии.',
    'RELEASE_REQUIRED': 'Необходимо решение ОТК о выпуске.',
    'HOLD_HISTORY_REQUIRED': 'Не удалось определить состояние партии до удержания.',
}


def _require_clear(reasons):
    if reasons:
        raise BusinessError(reasons[0], ERRORS[reasons[0]])


def _required_indicators(batch):
    norms = IndicatorNorm.objects.filter(
        item_id=batch.item_id, control_point_id__isnull=False,
    ).filter(Q(min_value__isnull=False) | Q(max_value__isnull=False))
    required = defaultdict(set)
    for point, indicator in norms.values_list('control_point_id', 'indicator_id'):
        if indicator in required[point]:
            return {}  # Неоднозначная норма, как при внесении результата.
        required[point].add(indicator)
    return required


def _signed_reports(batch):
    signatures = AuditLog.objects.filter(
        object_type='test_report', action='sign', object_id=OuterRef('pk'),
    ).order_by('-logged_at')
    reports = TestReport.objects.filter(
        sample__batch=batch, status=TestReport.Status.SIGNED,
    ).annotate(signed_at=Subquery(signatures.values('logged_at')[:1])).select_related(
        'sample',
    ).prefetch_related('results').order_by(F('signed_at').desc(nulls_last=True), '-id')
    latest = {}
    for report in reports:
        latest.setdefault(report.sample.control_point_id, report)
    return latest


def signed_reports_for_batch(batch):
    """Return the latest signed report for each control point of a batch."""
    return list(_signed_reports(batch).values())


def _report_error(report, required, after):
    if not report or not report.checked_by_id or not report.signed_at:
        return 'REPORT_REQUIRED'
    if not 0 <= (timezone.localdate(timezone=MOSCOW) - report.tested_on).days < REPORT_VALID_DAYS:
        return 'REPORT_EXPIRED'
    if after and (report.signed_at <= after or report.tested_on < after.astimezone(MOSCOW).date()):
        return 'RECHECK_REQUIRED'
    results = report.results.all()
    if after:
        # Подпись старого черновика после удержания не заменяет повторное испытание.
        new_results = AuditLog.objects.filter(
            object_type='test_result', action='add', logged_at__gt=after,
            object_id__in=[result.pk for result in results],
        ).values('object_id').distinct().count()
        if new_results != len(results):
            return 'RECHECK_REQUIRED'
    if not required.issubset({result.indicator_id for result in results}):
        return 'REPORT_INCOMPLETE'
    if report.conclusion != 'соответствует' or not all(result.is_compliant for result in results):
        return 'REPORT_FAILED'
    return None


def _signal_times(batch):
    cases = cases_for_batch(batch.pk)
    latest = cases.first()
    if not latest:
        return []
    # При вводе замера задним числом последним мог быть зарегистрирован другой сигнал.
    registered_at = AuditLog.objects.filter(
        object_type='nonconformity', action='signal', object_id__in=cases.values('pk'),
    ).order_by('-logged_at').values_list('logged_at', flat=True).first()
    return [latest.detected_at, registered_at] if registered_at else [latest.detected_at]


def _check_reports(batch, signal_times):
    hold = BatchRelease.objects.filter(batch=batch, decision='hold').order_by('-decided_at').first()
    events = list(signal_times)
    if hold:
        events.append(hold.decided_at)
    storage_hold = _storage_hold(batch)
    if storage_hold:
        events.append(storage_hold.checked_at)
        # Время проверки задаёт клиент, а партия удерживается с момента записи решения.
        event = _storage_hold_event(storage_hold)
        if event:
            events.append(event.logged_at)
    after = max(events, default=None)
    required = _required_indicators(batch)
    if not required:
        return [], ['NORM_REQUIRED']
    latest = _signed_reports(batch)
    reports = []
    reasons = []
    for point, indicators in sorted(required.items()):
        report = latest.get(point)
        error = _report_error(report, indicators, after)
        if error and error not in reasons:
            reasons.append(error)
        if report:
            reports.append({
                'id': report.pk, 'report_no': report.report_no, 'sample_id': report.sample_id,
                'control_point_id': point, 'tested_on': report.tested_on,
                'signed_at': report.signed_at,
                'conclusion': report.conclusion, 'status': report.status,
            })
    return reports, reasons


@transaction.atomic
def close_case(*, case_id, employee, done_note):
    case = get_object_or_404(Nonconformity.objects.select_for_update(), pk=case_id)
    if case.status != 'signal':
        raise BusinessError('INVALID_STATUS_TRANSITION', 'Закрыть можно только сигнал.')
    links = NonconformityBatch.objects.filter(nonconformity=case)
    batches = list(Batch.objects.select_for_update().filter(
        pk__in=links.values('batch_id'),
    ).order_by('pk'))
    if not batches:
        raise BusinessError('INVALID_STATUS_TRANSITION', 'У случая нет затронутых партий.')
    if len(batches) > 1 and case.source != 'storage':
        raise BusinessError('INVALID_STATUS_TRANSITION', 'Общее закрытие доступно для складского сигнала.')
    report_ids = []
    for batch in batches:
        reports, reasons = _check_reports(batch, _signal_times(batch))
        _require_clear(reasons)
        report_ids.extend(report['id'] for report in reports)
    case.status = 'closed'
    case.save(update_fields=['status'])
    case.batch_id = batches[0].pk if len(batches) == 1 else None
    AuditLog.objects.create(
        user_id=employee.user_id, logged_at=timezone.now(), object_type='nonconformity',
        object_id=case.pk, action='close', changes=json.dumps({
            'batch_id': case.batch_id, 'batch_ids': [batch.pk for batch in batches],
            'done_note': done_note, 'report_ids': report_ids,
        }, ensure_ascii=False),
    )
    return case


def release_check(batch, previous, *, signal_times=None, allowed_statuses=None):
    open_cases = list(cases_for_batch(batch.pk).exclude(status='closed').values('id', 'nc_no'))
    reasons = []
    if open_cases:
        reasons.append('NONCONFORMITY_OPEN')
    if batch.status not in (allowed_statuses or ACTIVE_STATUSES):
        reasons.append('INVALID_STATUS_TRANSITION')
    if batch.status == 'on_hold' or (previous and previous.decision == 'hold'):
        reasons.append('BATCH_ON_HOLD')
    if signal_times is None:
        signal_times = _signal_times(batch)
    reports, errors = _check_reports(batch, signal_times)
    reasons.extend(errors)
    return {
        'batch': {'id': batch.pk, 'batch_no': batch.batch_no, 'status': batch.status},
        'samples': list(batch.samples.order_by('id').values('id', 'sample_no')),
        'test_reports': reports, 'open_nonconformities': open_cases,
        'can_release': not reasons, 'blocking_reasons': reasons,
    }


def release_status(batch, decision):
    signal_times = _signal_times(batch)
    check = release_check(batch, decision, signal_times=signal_times)
    reasons = check['blocking_reasons']
    if (
        decision.decision != 'release'
        or any(r['signed_at'] and r['signed_at'] > decision.decided_at for r in check['test_reports'])
        or any(moment > decision.decided_at for moment in signal_times)
    ):
        reasons.append('RELEASE_REQUIRED')
    return {'is_released': not reasons, 'blocking_reasons': reasons}


def _storage_hold(batch):
    from storage.models import StorageCheck

    check = StorageCheck.objects.filter(
        batch=batch, check_type='storage_control', decision='hold',
    ).order_by('-checked_at', '-id').first()
    return check


def _storage_hold_event(check):
    return AuditLog.objects.filter(
        object_type='storage_check', object_id=check.pk, action='storage_control',
    ).first()


def _storage_resume_status(check):
    event = _storage_hold_event(check)
    try:
        status = json.loads(event.changes)['resume_status'] if event else None
    except (ValueError, KeyError, TypeError):
        status = None
    if status not in ACTIVE_STATUSES or status == 'on_hold':
        raise BusinessError('HOLD_HISTORY_REQUIRED', ERRORS['HOLD_HISTORY_REQUIRED'])
    return status


def _resume_status(batch, previous):
    # Повторное удержание до выпуска должно сохранить исходный этап той же партии.
    if previous and previous.decision in ('hold', 'lift_hold'):
        event = AuditLog.objects.filter(
            object_type='batch_release', object_id=previous.pk, action=previous.decision,
        ).first()
        try:
            status = json.loads(event.changes)['resume_status'] if event else None
        except (ValueError, KeyError, TypeError):
            status = None
        if status not in ACTIVE_STATUSES or status == 'on_hold':
            raise BusinessError('HOLD_HISTORY_REQUIRED', ERRORS['HOLD_HISTORY_REQUIRED'])
        return status
    check = _storage_hold(batch)
    if check:
        return _storage_resume_status(check)
    return batch.status


def _checked_transition(batch, decision, previous, resume_status):
    reasons = release_check(batch, previous)['blocking_reasons']
    if decision == 'lift_hold':
        has_hold = (previous and previous.decision == 'hold') or _storage_hold(batch)
        if batch.status != 'on_hold' or not has_hold:
            raise BusinessError('INVALID_STATUS_TRANSITION', 'Нет действующего удержания ОТК.')
        reasons.remove('BATCH_ON_HOLD')
        _require_clear(reasons)
        return 'on_control'

    _require_clear(reasons)
    if decision != 'release':
        raise BusinessError('INVALID_STATUS_TRANSITION', ERRORS['INVALID_STATUS_TRANSITION'])
    return resume_status


def _previous_request(employee, key, fingerprint):
    # Один пользователь может одновременно прислать один ключ для разных партий.
    Employee.objects.select_for_update().get(pk=employee.pk)
    event = AuditLog.objects.filter(
        user_id=employee.user_id, object_type='batch_release',
        logged_at__gt=timezone.now() - timedelta(hours=24),
        changes__startswith='{"key": "' + str(key) + '"',
    ).first()
    if not event:
        return None
    if json.loads(event.changes)['fingerprint'] != fingerprint:
        raise BusinessError('IDEMPOTENCY_CONFLICT', 'Этот ключ уже использован для другого запроса.')
    return BatchRelease.objects.get(pk=event.object_id)


@transaction.atomic
def decide(*, batch_id, employee, decision, reason=None, nonconformity_id=None,
           key=None, fingerprint=None):
    if key:
        previous = _previous_request(employee, key, fingerprint)
        if previous:
            return previous
    batch = get_object_or_404(Batch.objects.select_for_update(), pk=batch_id)
    if batch.status not in ACTIVE_STATUSES:
        raise BusinessError('INVALID_STATUS_TRANSITION', ERRORS['INVALID_STATUS_TRANSITION'])
    if nonconformity_id is not None:
        case = get_object_or_404(cases_for_batch(batch.pk), pk=nonconformity_id)
        if decision == 'hold' and case.status == 'closed':
            raise BusinessError('INVALID_STATUS_TRANSITION', 'Несоответствие уже закрыто.')

    before = batch.status
    previous = latest_decision(batch)
    resume_status = _resume_status(batch, previous)
    if decision == 'hold':
        if not reason or not reason.strip():
            raise BusinessError('REASON_REQUIRED', 'Укажите причину удержания.')
        if before == 'on_hold' or (previous and previous.decision == 'hold'):
            raise BusinessError('BATCH_ON_HOLD', 'Партия уже удерживается.')
        batch.status = 'on_hold'
    else:
        batch.status = _checked_transition(batch, decision, previous, resume_status)

    now = timezone.now()
    record = BatchRelease.objects.create(
        batch=batch, decision=decision, reason=reason, nonconformity_id=nonconformity_id,
        decided_by=employee, decided_at=now,
    )
    batch.save(update_fields=['status'])
    AuditLog.objects.create(
        logged_at=now, user_id=employee.user_id, object_type='batch_release',
        object_id=record.pk, action=decision, changes=json.dumps({
            'key': str(key) if key else None, 'fingerprint': fingerprint,
            'batch_id': batch.pk, 'before': before, 'after': batch.status, 'resume_status': resume_status,
        }),
    )
    return record
