from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from core.models import AuditLog, Batch, NormativeDocument

from .laboratory import sign_report
from .models import ControlPoint, Indicator, IndicatorNorm, Measurement, TestReport, TestResult


@override_settings(DEBUG=True)
class LaboratoryTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_core', stdout=StringIO())
        users = get_user_model().objects
        cls.tester = users.get(username='core_technologist')
        cls.checker = users.get(username='core_quality')
        cls.reader = users.get(username='core_store')
        cls.tester.groups.add(Group.objects.get(name='Ввод лабораторных данных'))
        cls.checker.groups.add(Group.objects.get(name='Заведующий лабораторией'))
        cls.reader.groups.add(Group.objects.get(name='Просмотр протоколов'))
        cls.batch = Batch.objects.get(batch_no='CORE-OIL-01')
        cls.point = ControlPoint.objects.create(code='IN', name='Приёмка')
        cls.method = NormativeDocument.objects.get(doc_number='CORE-DOC-01')
        cls.indicator = Indicator.objects.create(
            code='TEMP', name='Температура', unit='°C', indicator_type='physical', method_doc=cls.method,
        )
        cls.norm = IndicatorNorm.objects.create(
            item=cls.batch.item, indicator=cls.indicator, control_point=cls.point,
            min_value=0, max_value=20,
        )

    def setUp(self):
        self.login_as(self.tester)
        self.sample = {
            'sample_no': 'S-1', 'batch_id': self.batch.pk, 'control_point_id': self.point.pk,
            'sampled_at': '2026-09-10T12:00:00Z', 'amount': '50 мл',
        }
        self.reading = {
            'batch_id': self.batch.pk, 'control_point_id': self.point.pk,
            'indicator_id': self.indicator.pk, 'measured_at': '2026-09-10T12:05:00Z',
            'value_num': '20.0000',
        }

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')

    def post(self, path, data, expected=201):
        response = self.client.post('/api/v1/' + path, data, format='json')
        self.assertEqual(response.status_code, expected, response.data)
        return response.json()

    def get(self, path, **params):
        response = self.client.get('/api/v1/' + path, params)
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def draft(self):
        sample = self.post('samples/', {**self.sample, 'sampled_by_id': self.reader.employee.pk})
        self.assertEqual(sample['sampled_by_id'], self.tester.employee.pk)
        self.assertEqual(self.get(f"samples/{sample['id']}/"), sample)
        self.assertEqual(self.get('samples/', batch_id=self.batch.pk), [sample])
        report = self.post('test-reports/', {
            'sample_id': sample['id'], 'report_no': 'TR-1', 'report_type': 'laboratory',
            'tested_on': '2026-09-10', 'status': 'signed', 'conclusion': 'соответствует',
        })
        self.assertEqual(report['tester_id'], self.tester.employee.pk)
        self.assertEqual(report['status'], 'draft')
        self.assertIsNone(report['conclusion'])
        self.assertIsNone(report['checked_by_id'])
        return f"test-reports/{report['id']}/"

    def test_signed_report_keeps_limits_and_reads_unit_and_method_from_indicator(self):
        batch, = self.get('batches/', batch_no='CORE-OIL-01')
        point, = self.get('control-points/')
        indicator, = self.get('indicators/')
        norm, = self.get('indicator-norms/', item_id=batch['item_id'], control_point_id=point['id'])
        self.assertEqual(norm['indicator_id'], indicator['id'])

        path = self.draft()
        result = self.post(path + 'results/', {
            'indicator_id': indicator['id'], 'value_num': '0.0000',
            'unit': 'кг', 'min_value': '10', 'is_compliant': False,
        })
        self.assertEqual(result['min_value'], '0.0000')
        self.assertEqual(result['max_value'], '20.0000')
        self.assertTrue(result['is_compliant'])
        self.assertEqual(result['unit'], '°C')
        self.assertEqual(result['method_doc_id'], self.method.pk)
        self.assertEqual(self.get('test-reports/', batch_id=batch['id'], status='signed'), [])
        self.post(path + 'sign/', {}, 403)

        IndicatorNorm.objects.filter(pk=self.norm.pk).update(min_value=5)
        self.login_as(self.checker)
        signed = self.post(path + 'sign/', {'checked_by_id': self.reader.employee.pk}, 200)
        self.assertEqual(signed['status'], 'signed')
        self.assertEqual(signed['conclusion'], 'соответствует')
        self.assertEqual(signed['checked_by_id'], self.checker.employee.pk)
        self.assertNotIn('signed_at', signed)
        self.assertEqual(signed['results'], [result])
        event = AuditLog.objects.get(object_type='test_report', object_id=signed['id'], action='sign')
        self.assertEqual(event.user, self.checker)
        self.assertIsNotNone(event.logged_at)
        self.login_as(self.reader)
        self.assertEqual(self.get(path), signed)
        self.assertEqual(self.get('test-reports/', batch_id=batch['id'], status='signed'), [signed])
        other = Batch.objects.get(batch_no='CORE-SEED-01')
        self.assertEqual(self.get('test-reports/', batch_id=other.pk), [])
        Indicator.objects.filter(pk=self.indicator.pk).update(unit='град. Цельсия', method_doc=None)
        updated = {**result, 'unit': 'град. Цельсия', 'method_doc_id': None}
        self.assertEqual(self.get(path)['results'], [updated])

    def test_failed_indicator_determines_conclusion_and_signature_is_final(self):
        path = self.draft()
        self.login_as(self.checker)
        self.assertEqual(self.post(path + 'sign/', {}, 409)['code'], 'REPORT_INCOMPLETE')
        bad = {'indicator_id': self.indicator.pk, 'value_num': '20.0001', 'is_compliant': True}
        self.assertFalse(self.post(path + 'results/', bad)['is_compliant'])
        self.assertEqual(self.post(path + 'results/', bad, 409)['code'], 'DUPLICATE_KEY')
        second = Indicator.objects.create(code='M', name='Масса', unit='г', indicator_type='physical')
        IndicatorNorm.objects.create(
            item=self.batch.item, control_point=self.point, indicator=second, min_value=1,
        )
        good = {'indicator_id': second.pk, 'value_num': '1'}
        self.assertTrue(self.post(path + 'results/', good)['is_compliant'])
        signed = self.post(path + 'sign/', {'conclusion': 'соответствует'}, 200)
        self.assertEqual(signed['conclusion'], 'не соответствует')
        self.assertEqual(self.post(path + 'sign/', {}, 409)['code'], 'REPORT_NOT_DRAFT')
        self.assertEqual(self.post(path + 'results/', good, 409)['code'], 'REPORT_NOT_DRAFT')
        self.assertEqual(TestResult.objects.count(), 2)
        self.assertEqual(AuditLog.objects.filter(action='sign').count(), 1)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'transferred')

    def test_measurement_uses_only_matching_norm_and_includes_upper_boundary(self):
        for other in [
            {'item': Batch.objects.get(batch_no='CORE-GRAPE-01').item, 'control_point': self.point},
            {'item': self.batch.item, 'control_point': ControlPoint.objects.create(code='B', name='Б')},
        ]:
            IndicatorNorm.objects.create(indicator=self.indicator, max_value=1, **other)
        data = self.post('measurements/', self.reading)
        self.assertEqual(data['measured_by_id'], self.tester.employee.pk)
        self.assertEqual(data['unit'], '°C')
        self.assertNotIn('control_point_id', data)
        self.assertNotIn('min_value', data)
        self.assertNotIn('max_value', data)
        self.assertTrue(data['is_compliant'])
        self.assertEqual(self.get('measurements/', batch_id=self.batch.pk), [data])
        self.assertFalse(self.post('measurements/', {**self.reading, 'value_num': '-0.0001'})['is_compliant'])

    def test_missing_or_ambiguous_norm_cannot_give_positive_result(self):
        path = self.draft()
        IndicatorNorm.objects.create(
            item=self.batch.item, control_point=self.point, indicator=self.indicator, min_value=10,
        )
        for count in (2, 0):
            with self.subTest(norms=count):
                if not count:
                    IndicatorNorm.objects.all().delete()
                self.assertIsNone(self.post('measurements/', self.reading)['is_compliant'])
                error = self.post(path + 'results/', self.reading, 409)
                self.assertEqual(error['code'], 'NORM_REQUIRED')
        self.assertFalse(TestResult.objects.exists())
        self.assertEqual(TestReport.objects.get().status, 'draft')

    def test_invalid_inputs_and_duplicate_numbers(self):
        sample = self.sample.copy()
        del sample['batch_id']
        error = self.post('samples/', sample, 400)
        self.assertEqual(error['code'], 'VALIDATION_ERROR')
        self.assertEqual(error['details'][0]['field'], 'batch_id')
        self.post('samples/', {**self.sample, 'batch_id': self.batch.pk + 0.5}, 400)
        path = self.draft()
        self.assertEqual(self.post('samples/', self.sample, 409)['code'], 'DUPLICATE_KEY')
        self.post(path + 'results/', {'indicator_id': self.indicator.pk}, 400)
        self.post('test-reports/99999/results/', self.reading, 404)
        self.assertEqual(self.client.get('/api/v1/test-reports/?batch_id=x').status_code, 400)
        self.assertFalse(TestResult.objects.exists())

    def test_inconsistent_limits_and_missing_unit_block_recording(self):
        IndicatorNorm.objects.update(min_value=21)
        self.assertEqual(self.post('measurements/', self.reading, 409)['code'], 'INVALID_NORM')
        Indicator.objects.update(unit=None)
        self.assertEqual(self.post('measurements/', self.reading, 409)['code'], 'UNIT_REQUIRED')
        self.assertFalse(Measurement.objects.exists())

    def test_signature_rolls_back_if_audit_fails(self):
        path = self.draft()
        self.post(path + 'results/', self.reading)
        report = TestReport.objects.get()
        with patch.object(AuditLog.objects, 'create', side_effect=RuntimeError('audit failed')):
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                sign_report(report_id=report.pk, employee=self.checker.employee)
        report.refresh_from_db()
        self.assertEqual(report.status, 'draft')
        self.assertFalse(AuditLog.objects.filter(action='sign').exists())
        self.assertIsNone(report.checked_by_id)
        self.assertIsNone(report.conclusion)

    def test_all_methods_require_authentication_and_explicit_rights(self):
        self.client.credentials()
        self.assertEqual(self.client.get('/api/v1/test-reports/').status_code, 401)
        self.login_as(get_user_model().objects.create_user(username='visitor'))
        for method, paths in [
            ('get', ['indicators/', 'control-points/', 'indicator-norms/', 'measurements/',
                     'samples/', 'samples/1/', 'test-reports/', 'test-reports/1/']),
            ('post', ['samples/', 'measurements/', 'test-reports/',
                      'test-reports/1/results/', 'test-reports/1/sign/']),
        ]:
            for path in paths:
                with self.subTest(method=method, path=path):
                    response = getattr(self.client, method)('/api/v1/' + path)
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.data['code'], 'PERMISSION_DENIED')

    def test_write_needs_active_employee_even_with_permission(self):
        self.tester.employee.is_active = False
        self.tester.employee.save()
        self.post('measurements/', self.reading, 403)
        self.assertFalse(Measurement.objects.exists())
