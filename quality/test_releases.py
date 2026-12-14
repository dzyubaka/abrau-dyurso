from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from core.models import AuditLog, Batch

from . import releases
from .laboratory import add_result, sign_report
from .models import (
    BatchRelease, ControlPoint, Indicator, IndicatorNorm, Nonconformity, NonconformityBatch,
    Sample, TestReport,
)


@override_settings(DEBUG=True)
class ReleaseTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_core', stdout=StringIO())
        users = get_user_model().objects
        cls.otk = users.get(username='core_quality')
        cls.quality = users.get(username='core_technologist')
        cls.warehouse = users.get(username='core_store')
        cls.otk.groups.add(Group.objects.get(name='Выпуск партий ОТК'))
        cls.quality.groups.add(Group.objects.get(name='ОКК'))
        cls.warehouse.groups.add(Group.objects.get(name='Просмотр решений ОТК'))
        cls.batch = Batch.objects.get(batch_no='CORE-OIL-01')
        cls.batch.status = 'in_storage'
        cls.batch.save(update_fields=['status'])
        cls.point = ControlPoint.objects.create(code='IN', name='Приёмка')
        cls.indicator = Indicator.objects.create(
            code='TEMP', name='Температура', unit='°C', indicator_type='physical',
        )
        IndicatorNorm.objects.create(
            item=cls.batch.item, indicator=cls.indicator, control_point=cls.point,
            min_value=0, max_value=20,
        )
        cls.sample = Sample.objects.create(
            sample_no='S', batch=cls.batch, control_point=cls.point,
            sampled_at=timezone.now(), sampled_by=cls.quality.employee,
        )

    def setUp(self):
        self.login(self.otk)
        self.check_url = f'batches/{self.batch.pk}/release-check/'
        self.decision_url = f'batches/{self.batch.pk}/release-decision/'
        self.hold = {'batch_id': self.batch.pk, 'decision': 'hold', 'reason': 'Нарушение хранения'}
        self.release = {'batch_id': self.batch.pk, 'decision': 'release'}
        self.signal = {
            'batch_id': self.batch.pk, 'nc_no': 'NC-1', 'source': 'storage',
            'description': 'Превышена температура',
        }

    def login(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')

    def post(self, path, body, expected=201, **headers):
        response = self.client.post('/api/v1/' + path, body, format='json', **headers)
        self.assertEqual(response.status_code, expected, response.data)
        return response.json()

    def get(self, path, expected=200, **params):
        response = self.client.get('/api/v1/' + path, params)
        self.assertEqual(response.status_code, expected, response.data)
        return response.json()

    def report(self, value=20, *, days_ago=0, sign=True, sample=None):
        report = TestReport.objects.create(
            report_no=str(TestReport.objects.count() + 1), sample=sample or self.sample,
            tested_on=timezone.localdate(timezone=releases.MOSCOW) - timedelta(days=days_ago),
            tester=self.quality.employee, report_type='laboratory',
        )
        add_result(
            report_id=report.pk, indicator=self.indicator, value_num=value,
            employee=self.quality.employee,
        )
        if sign:
            return sign_report(report_id=report.pk, employee=self.quality.employee)
        return report

    def test_release_requires_separate_permission_and_active_employee(self):
        self.client.credentials()
        self.get(self.decision_url, 401)
        self.login(get_user_model().objects.create_user(username='visitor'))
        for path in (self.check_url, self.decision_url, 'nonconformities/'):
            self.get(path, 403)
        self.post('nonconformities/', self.signal, 403)
        self.post('batch-releases/', self.hold, 403)
        self.report()
        self.login(self.warehouse)
        self.get(self.decision_url, 404)
        self.get(self.check_url, 403)
        self.post('batch-releases/', self.release, 403)
        self.otk.groups.remove(Group.objects.get(name='Выпуск партий ОТК'))
        self.otk.groups.add(Group.objects.get(name='Заведующий лабораторией'))
        self.login(self.otk)
        self.get(self.check_url, 403)
        self.post('batch-releases/', self.release, 403)
        self.otk.groups.add(Group.objects.get(name='Выпуск партий ОТК'))
        self.otk.employee.is_active = False
        self.otk.employee.save()
        self.post('batch-releases/', self.release, 403)
        self.assertFalse(BatchRelease.objects.exists())

    def test_hold_reason_actor_and_idempotency(self):
        self.post('batch-releases/', {**self.hold, 'reason': ' '}, 400)
        self.post('batch-releases/', self.hold, 400, HTTP_IDEMPOTENCY_KEY='bad')
        headers = {'HTTP_IDEMPOTENCY_KEY': str(uuid4())}
        body = {**self.hold, 'decided_by_id': self.warehouse.employee.pk}
        decision = self.post('batch-releases/', body, **headers)
        self.assertEqual(decision['decided_by_id'], self.otk.employee.pk)
        self.assertEqual(decision, self.post('batch-releases/', body, **headers))
        conflict = self.post('batch-releases/', self.release, 409, **headers)
        self.assertEqual(conflict['code'], 'IDEMPOTENCY_CONFLICT')
        self.assertEqual(BatchRelease.objects.count(), 1)
        event = AuditLog.objects.get(object_type='batch_release')
        self.assertEqual(event.user, self.otk)
        self.assertEqual(event.object_id, decision['id'])
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'on_hold')
        self.login(self.warehouse)
        self.assertEqual(self.get(self.decision_url)['reason'], self.hold['reason'])

    def test_rollback_on_failed_audit(self):
        with patch.object(AuditLog.objects, 'create', side_effect=RuntimeError('audit failed')):
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                releases.decide(**self.hold, employee=self.otk.employee)
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                releases.register_case(**self.signal, employee=self.quality.employee)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'in_storage')
        self.assertFalse(BatchRelease.objects.exists())
        self.assertFalse(Nonconformity.objects.exists())

    def test_case_must_match_batch_and_blocks_release(self):
        report = self.report()
        self.login(self.quality)
        other = Batch.objects.get(batch_no='CORE-SEED-01')
        self.post('nonconformities/', {
            **self.signal, 'test_report_id': report.pk, 'batch_id': other.pk,
        }, 400)
        signal = self.post('nonconformities/', {**self.signal, 'status': 'closed'})
        self.assertEqual(signal['status'], 'signal')
        self.assertEqual(signal['detected_by_id'], self.quality.employee.pk)
        self.login(self.otk)
        self.assertEqual(self.get('nonconformities/', batch_id=self.batch.pk, status='open'), [signal])
        self.assertEqual(self.get('nonconformities/', batch_id=other.pk), [])
        self.assertFalse(self.get(self.check_url)['can_release'])
        self.assertEqual(self.post('batch-releases/', self.release, 409)['code'], 'NONCONFORMITY_OPEN')
        self.assertFalse(BatchRelease.objects.exists())

    def test_requires_signed_positive_report_and_unambiguous_norms(self):
        def blocked(code):
            check = self.get(self.check_url)
            self.assertFalse(check['can_release'])
            self.assertIn(code, check['blocking_reasons'])
            self.assertEqual(self.post('batch-releases/', self.release, 409)['code'], code)

        blocked('REPORT_REQUIRED')
        self.report(sign=False)
        blocked('REPORT_REQUIRED')
        self.report()
        self.assertTrue(self.get(self.check_url)['can_release'])
        self.report(value=21)
        blocked('REPORT_FAILED')
        self.report()
        second = Indicator.objects.create(code='M', name='Масса', unit='г', indicator_type='physical')
        IndicatorNorm.objects.create(
            item=self.batch.item, indicator=second, control_point=self.point, min_value=1,
        )
        blocked('REPORT_INCOMPLETE')
        IndicatorNorm.objects.create(
            item=self.batch.item, indicator=second, control_point=self.point, max_value=30,
        )
        blocked('NORM_REQUIRED')
        IndicatorNorm.objects.all().delete()
        blocked('NORM_REQUIRED')
        self.assertFalse(BatchRelease.objects.exists())

    def test_hold_cannot_reference_case_from_another_batch(self):
        self.login(self.quality)
        other = Batch.objects.get(batch_no='CORE-GRAPE-01')
        signal = self.post('nonconformities/', {**self.signal, 'batch_id': other.pk})
        self.login(self.otk)
        self.post('batch-releases/', {**self.hold, 'nonconformity_id': signal['id']}, 404)
        self.assertFalse(BatchRelease.objects.exists())

    def test_issued_batch_cannot_be_returned_to_storage(self):
        self.report()
        Batch.objects.filter(pk=self.batch.pk).update(status='issued')
        self.assertFalse(self.get(self.check_url)['can_release'])
        for body in (self.hold, self.release):
            self.assertEqual(
                self.post('batch-releases/', body, 409)['code'], 'INVALID_STATUS_TRANSITION',
            )
        self.assertFalse(BatchRelease.objects.exists())

    def test_oil_requires_new_control_closure_lift_and_separate_release(self):
        self.report()
        self.post('batch-releases/', self.release)
        self.assertTrue(self.get(self.decision_url)['is_released'])
        draft = self.report(sign=False)
        self.login(self.quality)
        case = self.post('nonconformities/', self.signal)
        close_url = f"nonconformities/{case['id']}/close/"
        measure = {'done_note': 'Температура восстановлена'}
        self.login(self.otk)
        self.assertFalse(self.get(self.decision_url)['is_released'])
        self.post(close_url, measure, 403)
        hold = self.post('batch-releases/', {**self.hold, 'nonconformity_id': case['id']})
        lift = {'batch_id': self.batch.pk, 'decision': 'lift_hold'}
        for action in (lift, self.release):
            self.assertEqual(self.post('batch-releases/', action, 409)['code'], 'NONCONFORMITY_OPEN')
        self.login(self.warehouse)
        self.assertFalse(self.get(self.decision_url)['is_released'])
        self.assertEqual(self.get(self.decision_url)['id'], hold['id'])
        self.login(self.quality)
        self.post(close_url, {'done_note': ''}, 400)
        self.assertEqual(self.post(close_url, measure, 409)['code'], 'RECHECK_REQUIRED')
        sign_report(report_id=draft.pk, employee=self.quality.employee)
        self.assertEqual(self.post(close_url, measure, 409)['code'], 'RECHECK_REQUIRED')
        self.report(value=21)
        self.assertEqual(self.post(close_url, measure, 409)['code'], 'REPORT_FAILED')
        report = self.report()
        self.assertEqual(self.post(close_url, measure, 200)['status'], 'closed')
        self.post(close_url, measure, 409)
        event = AuditLog.objects.get(object_type='nonconformity', action='close')
        self.assertIn(measure['done_note'], event.changes)
        self.assertEqual(event.user, self.quality)
        self.login(self.otk)
        self.assertEqual(self.post('batch-releases/', self.release, 409)['code'], 'BATCH_ON_HOLD')
        self.post('batch-releases/', lift)
        check = self.get(self.check_url)
        self.assertEqual(check['batch']['status'], 'on_control')
        self.assertTrue(check['can_release'])
        self.assertEqual(check['test_reports'][0]['id'], report.pk)
        self.assertEqual(check['open_nonconformities'], [])
        self.assertFalse(self.get(self.decision_url)['is_released'])
        self.assertEqual(self.get(self.decision_url)['decision'], 'lift_hold')
        self.post('batch-releases/', lift, 409)
        self.post('batch-releases/', self.release)
        self.login(self.warehouse)
        decision = self.get(self.decision_url)
        self.assertTrue(decision['is_released'])
        self.assertEqual(decision['blocking_reasons'], [])
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'in_storage')
        self.assertEqual(self.batch.quantity, 12)
        self.report(value=21)
        self.assertFalse(self.get(self.decision_url)['is_released'])
        self.report()
        stale = self.get(self.decision_url)
        self.assertFalse(stale['is_released'])
        self.assertEqual(stale['blocking_reasons'], ['RELEASE_REQUIRED'])
        self.login(self.otk)
        self.post('batch-releases/', self.release)
        self.assertTrue(self.get(self.decision_url)['is_released'])

    def test_validity_includes_test_day_and_rejects_future_dates(self):
        self.report(days_ago=6)
        self.assertTrue(self.get(self.check_url)['can_release'])
        for age in (7, -1):
            self.report(days_ago=age)
            self.assertEqual(self.post('batch-releases/', self.release, 409)['code'], 'REPORT_EXPIRED')

    def test_expiry_at_moscow_midnight(self):
        midnight = datetime(2026, 12, 7, 21, tzinfo=UTC)
        with patch('django.utils.timezone.now', return_value=midnight - timedelta(seconds=1)):
            self.report(days_ago=6)
            self.assertTrue(self.get(self.check_url)['can_release'])
        with patch('django.utils.timezone.now', return_value=midnight):
            self.assertEqual(self.get(self.check_url)['blocking_reasons'], ['REPORT_EXPIRED'])
            self.report()
            self.assertTrue(self.get(self.check_url)['can_release'])

    def test_repeated_hold_retains_storage_stage(self):
        for _ in range(2):
            self.post('batch-releases/', self.hold)
            self.report()
            self.post('batch-releases/', {'batch_id': self.batch.pk, 'decision': 'lift_hold'})
        self.post('batch-releases/', self.release)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'in_storage')

    def test_status_change_cannot_bypass_hold_or_missing_audit(self):
        self.post('batch-releases/', self.hold)
        self.report()
        Batch.objects.filter(pk=self.batch.pk).update(status='in_storage')
        self.assertFalse(self.get(self.check_url)['can_release'])
        self.assertEqual(self.post('batch-releases/', self.release, 409)['code'], 'BATCH_ON_HOLD')
        Batch.objects.filter(pk=self.batch.pk).update(status='on_hold')
        AuditLog.objects.filter(object_type='batch_release').update(changes=None)
        lift = {'batch_id': self.batch.pk, 'decision': 'lift_hold'}
        self.assertEqual(self.post('batch-releases/', lift, 409)['code'], 'HOLD_HISTORY_REQUIRED')

    def test_close_cannot_clear_other_affected_batches(self):
        self.login(self.quality)
        case = self.post('nonconformities/', self.signal)
        NonconformityBatch.objects.create(
            nonconformity_id=case['id'], batch=Batch.objects.get(batch_no='CORE-GRAPE-01'),
        )
        self.report()
        self.post(f"nonconformities/{case['id']}/close/", {'done_note': 'Проверено'}, 409)
        self.assertEqual(Nonconformity.objects.get().status, 'signal')

    def test_all_control_points_required_and_hold_without_case(self):
        Batch.objects.filter(pk=self.batch.pk).update(status='transferred')
        self.post('batch-releases/', self.hold)
        lift = {'batch_id': self.batch.pk, 'decision': 'lift_hold'}
        self.assertEqual(self.post('batch-releases/', lift, 409)['code'], 'REPORT_REQUIRED')
        self.report()
        point = ControlPoint.objects.create(code='OUT', name='Выдача')
        IndicatorNorm.objects.create(
            item=self.batch.item, indicator=self.indicator, control_point=point, min_value=1,
        )
        self.assertEqual(self.post('batch-releases/', lift, 409)['code'], 'REPORT_REQUIRED')
        sample = Sample.objects.create(
            sample_no='OUT', batch=self.batch, control_point=point,
            sampled_at=timezone.now(), sampled_by=self.quality.employee,
        )
        self.report(sample=sample)
        self.post('batch-releases/', lift)
        self.post('batch-releases/', self.release)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'transferred')
