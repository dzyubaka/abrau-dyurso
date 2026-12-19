import json
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from core.models import AuditLog, Batch, Department, Item
from quality import releases
from quality.laboratory import add_result, sign_report
from quality.models import (
    ControlPoint, Indicator, IndicatorNorm, Measurement, Nonconformity,
    NonconformityBatch, Sample, TestReport,
)

from . import operations
from .models import StockOperation, StorageCheck, StorageLocation


MOSCOW = ZoneInfo('Europe/Moscow')


@override_settings(DEBUG=True)
class StorageControlTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_core', stdout=StringIO())
        users = get_user_model().objects
        cls.store = users.get(username='core_store')
        cls.tech = users.get(username='core_technologist')
        cls.otk = users.get(username='core_quality')
        cls.store.groups.add(Group.objects.get(name='Приёмка и размещение'))
        cls.tech.groups.add(Group.objects.get(name='Контроль хранения'))
        cls.tech.groups.add(Group.objects.get(name='ОКК'))
        cls.otk.groups.add(Group.objects.get(name='Выпуск партий ОТК'))

        cls.warehouse = Department.objects.get(code='CORE-STORE')
        cls.production = Department.objects.get(code='CORE-PROD')
        cls.oil = Batch.objects.get(batch_no='CORE-OIL-01')
        cls.item = cls.oil.item
        cls.item.shelf_life_days = 365
        cls.item.save(update_fields=['shelf_life_days'])
        cls.oil.status = 'in_storage'
        cls.oil.department = cls.warehouse
        cls.oil.expiry_date = timezone.localdate(timezone=MOSCOW) + timedelta(days=365)
        cls.oil.save(update_fields=['status', 'department', 'expiry_date'])

        cls.storage_point = ControlPoint.objects.create(
            code='STORAGE', name='Хранение', process_code='2.5',
        )
        cls.indicator = Indicator.objects.create(
            code='RH_AIR', name='Относительная влажность воздуха', unit='%',
            indicator_type='physical',
        )
        IndicatorNorm.objects.create(
            item=cls.item, indicator=cls.indicator, control_point=cls.storage_point,
            max_value=Decimal('70'),
        )
        cls.sample = Sample.objects.create(
            sample_no='S-OIL', batch=cls.oil, control_point=cls.storage_point,
            sampled_at=timezone.now(), sampled_by=cls.tech.employee,
        )
        cls.loc_oil = StorageLocation.objects.create(
            code='OIL-A', name='Склад масла A', location_type='ячейка',
            department=cls.warehouse, capacity=Decimal('100'), capacity_unit='л',
            status='occupied',
        )
        cls.loc_oil_b = StorageLocation.objects.create(
            code='OIL-B', name='Склад масла B', location_type='ячейка',
            department=cls.warehouse, capacity=Decimal('100'), capacity_unit='л',
            status='free',
        )
        cls.loc_oil_small = StorageLocation.objects.create(
            code='OIL-S', name='Малая ячейка масла', location_type='ячейка',
            department=cls.warehouse, capacity=Decimal('5'), capacity_unit='л',
            status='free',
        )
        cls.loc_empty = StorageLocation.objects.create(
            code='EMPTY', name='Пустое место', location_type='ячейка',
            department=cls.warehouse, capacity=Decimal('100'), capacity_unit='л',
            status='free',
        )

        op_time = timezone.now() - timedelta(hours=5)
        StockOperation.objects.create(
            op_no='РЗМ-OIL', op_type='placement', op_at=op_time, batch=cls.oil,
            quantity=Decimal('12'), to_location=cls.loc_oil, employee=cls.store.employee,
        )

        cls.raw_item = Item.objects.create(
            code='TEST-RAW', name='Подготовленные косточки', item_type='raw_material',
            unit='кг', shelf_life_days=365,
        )
        IndicatorNorm.objects.create(
            item=cls.raw_item, indicator=cls.indicator, control_point=cls.storage_point,
            max_value=Decimal('70'),
        )
        cls.raw = Batch.objects.create(
            batch_no='TEST-RAW-01', item=cls.raw_item, quantity=Decimal('10'),
            created_at=op_time, department=cls.warehouse,
            expiry_date=timezone.localdate(timezone=MOSCOW) + timedelta(days=365),
            status='in_storage',
        )
        cls.loc_raw = StorageLocation.objects.create(
            code='RAW-A', name='Склад сырья A', location_type='ячейка',
            department=cls.warehouse, capacity=Decimal('100'), capacity_unit='кг',
            status='occupied',
        )
        cls.loc_raw_b = StorageLocation.objects.create(
            code='RAW-B', name='Склад сырья B', location_type='ячейка',
            department=cls.warehouse, capacity=Decimal('100'), capacity_unit='кг',
            status='free',
        )
        cls.loc_raw_small = StorageLocation.objects.create(
            code='RAW-S', name='Малая сырьевая ячейка', location_type='ячейка',
            department=cls.warehouse, capacity=Decimal('5'), capacity_unit='кг',
            status='free',
        )
        StockOperation.objects.create(
            op_no='РЗМ-RAW', op_type='placement', op_at=op_time, batch=cls.raw,
            quantity=Decimal('10'), to_location=cls.loc_raw, employee=cls.store.employee,
        )

        report = TestReport.objects.create(
            report_no='TR-OIL-INIT', sample=cls.sample,
            tested_on=timezone.localdate(timezone=MOSCOW), tester=cls.tech.employee,
            report_type='laboratory',
        )
        add_result(
            report_id=report.pk, indicator=cls.indicator, value_num=Decimal('50'),
            employee=cls.tech.employee,
        )
        sign_report(report_id=report.pk, employee=cls.tech.employee)
        releases.decide(batch_id=cls.oil.pk, employee=cls.otk.employee, decision='release')

    def login(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')

    def get(self, path, expected=200, **params):
        response = self.client.get('/api/v1/' + path, params)
        self.assertEqual(response.status_code, expected, response.data)
        return response.json()

    def post(self, path, body, expected=201, **headers):
        response = self.client.post('/api/v1/' + path, body, format='json', **headers)
        self.assertEqual(response.status_code, expected, response.data)
        return response.json()

    def now(self):
        return timezone.now().isoformat()

    def measurement_body(self, value='78', measured_at=None, **extra):
        return {
            'indicator_id': self.indicator.pk,
            'control_point_id': self.storage_point.pk,
            'measured_at': measured_at or self.now(),
            'value_num': value,
            'note': 'Проверка условий хранения',
            **extra,
        }

    def check_body(self, decision='hold', checked_at=None, **extra):
        return {
            'checked_at': checked_at or self.now(),
            'decision': decision,
            'note': 'Итоги контроля хранения',
            **extra,
        }

    def relocation_body(
        self, *, batch, from_location, to_location, quantity='4', order_ref='ЗД-1',
        op_at=None,
    ):
        return {
            'order_ref': order_ref,
            'from_location_id': from_location.pk,
            'to_location_id': to_location.pk,
            'quantity': quantity,
            'op_at': op_at or self.now(),
        }

    def issue_body(
        self, *, batch=None, from_location=None, to_department=None, quantity='1',
        order_ref='ЗД-ВЫД', op_at=None,
    ):
        batch = batch or self.oil
        from_location = from_location or self.loc_oil
        to_department = to_department or self.production
        return {
            'order_ref': order_ref,
            'from_location_id': from_location.pk,
            'to_department_id': to_department.pk,
            'quantity': quantity,
            'op_at': op_at or self.now(),
        }

    def new_report(self, value='50', *, sample=None):
        report = TestReport.objects.create(
            report_no=f'TR-{uuid4().hex[:10]}', sample=sample or self.sample,
            tested_on=timezone.localdate(timezone=MOSCOW), tester=self.tech.employee,
            report_type='laboratory',
        )
        add_result(
            report_id=report.pk, indicator=self.indicator, value_num=Decimal(value),
            employee=self.tech.employee,
        )
        return sign_report(report_id=report.pk, employee=self.tech.employee)

    def test_storage_norms_measurements_and_signal(self):
        self.login(self.store)
        norms = self.get('storage-norms/', item_id=self.item.pk)
        self.assertEqual(len(norms), 1)
        self.assertEqual(norms[0]['indicator']['code'], 'RH_AIR')
        self.assertEqual(norms[0]['control_point']['code'], 'STORAGE')
        self.assertEqual(norms[0]['indicator_norm']['max_value'], '70.0000')
        self.assertEqual(self.get('storage-norms/', item_id=999999), [])
        self.assertEqual(
            self.get(f'storage-locations/{self.loc_oil.pk}/measurements/'), [],
        )

        result = self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            self.measurement_body(value='78'),
        )
        measurement = result['measurement']
        self.assertIs(measurement['is_compliant'], False)
        self.assertEqual(measurement['location_id'], self.loc_oil.pk)
        self.assertEqual(measurement['measured_by_id'], self.store.employee.pk)
        self.assertIs(Measurement.objects.get(pk=measurement['id']).is_compliant, False)
        case = result['nonconformity']
        self.assertIsNotNone(case)
        self.assertEqual(case['source'], 'storage')
        self.assertEqual(case['status'], 'signal')
        self.assertEqual(case['measurement_id'], measurement['id'])
        self.assertTrue(NonconformityBatch.objects.filter(
            nonconformity_id=case['id'], batch=self.oil,
        ).exists())

        compliant = self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            self.measurement_body(value='50'),
        )
        self.assertIs(compliant['measurement']['is_compliant'], True)
        self.assertIsNone(compliant['nonconformity'])

        today = timezone.localdate(timezone=MOSCOW)
        listed = self.get(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            date_from=today.isoformat(), date_to=today.isoformat(),
        )
        self.assertEqual(
            {row['id'] for row in listed},
            {measurement['id'], compliant['measurement']['id']},
        )
        self.assertEqual(self.get(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            date_from=(today + timedelta(days=1)).isoformat(),
        ), [])
        error = self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            self.measurement_body(
                value='50', measured_at=(timezone.now() + timedelta(days=1)).isoformat(),
            ),
            expected=409,
        )
        self.assertEqual(error['code'], 'CHRONOLOGY_ERROR')

        empty = self.post(
            f'storage-locations/{self.loc_empty.pk}/measurements/',
            self.measurement_body(value='50'),
        )
        self.assertIsNone(empty['measurement']['is_compliant'])
        self.assertIsNone(empty['nonconformity'])

    def test_storage_control_hold_blocks_issue_and_links_case(self):
        self.login(self.store)
        measurement = self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            self.measurement_body(value='78'),
        )
        self.login(self.tech)
        result = self.post(
            f'batches/{self.oil.pk}/storage-checks/', self.check_body(decision='hold'),
        )
        check = result['storage_check']
        self.assertEqual(check['check_type'], 'storage_control')
        self.assertIs(check['conditions_ok'], False)
        self.assertIs(check['expiry_ok'], True)
        self.assertEqual(check['decision'], 'hold')
        self.assertEqual(check['checked_by_id'], self.tech.employee.pk)
        self.assertEqual(check['nonconformity_id'], measurement['nonconformity']['id'])
        self.assertEqual(result['batch']['status'], 'on_hold')
        self.assertEqual(result['nonconformity']['id'], measurement['nonconformity']['id'])
        error = self.post(
            f'batches/{self.oil.pk}/storage-checks/', self.check_body(decision='hold'),
            expected=409,
        )
        self.assertEqual(error['code'], 'BATCH_ON_HOLD')

        self.login(self.store)
        readiness = self.get(f'batches/{self.oil.pk}/movement-readiness/')
        self.assertEqual(readiness['allowed_operations'], [])
        self.assertIn('BATCH_ON_HOLD', readiness['reasons'])
        self.assertEqual(readiness['last_storage_check']['id'], check['id'])
        self.assertEqual(readiness['balances'][0]['quantity'], '12.000')
        error = self.post(
            f'batches/{self.oil.pk}/issues/', self.issue_body(), expected=409,
        )
        self.assertEqual(error['code'], 'BATCH_ON_HOLD')
        self.assertEqual(
            operations.batch_balance_rows(self.oil.pk)[self.loc_oil.pk], Decimal('12.000'),
        )

    def test_expiry_and_unfit_block_movement(self):
        self.login(self.tech)
        self.oil.expiry_date = timezone.localdate(timezone=MOSCOW) - timedelta(days=1)
        self.oil.save(update_fields=['expiry_date'])
        result = self.post(
            f'batches/{self.oil.pk}/storage-checks/', self.check_body(decision='unfit'),
        )
        self.assertIs(result['storage_check']['expiry_ok'], False)
        self.assertIsNone(result['storage_check']['conditions_ok'])
        self.assertIsNotNone(result['storage_check']['nonconformity_id'])
        self.assertEqual(result['batch']['status'], 'unfit')
        self.login(self.store)
        error = self.post(
            f'batches/{self.oil.pk}/issues/', self.issue_body(), expected=409,
        )
        self.assertEqual(error['code'], 'BATCH_UNFIT')

    def test_shared_signal_requires_all_batches_before_closure(self):
        other = Batch.objects.create(
            batch_no='OIL-02', item=self.item, quantity=3, created_at=timezone.now(),
            department=self.warehouse, status='in_storage', expiry_date=self.oil.expiry_date,
        )
        StockOperation.objects.create(
            op_no='PLACE-02', op_type='placement', op_at=timezone.now(), batch=other,
            quantity=3, to_location=self.loc_oil, employee=self.store.employee,
        )
        batch_ids = [self.oil.pk, other.pk]
        measured_at = self.now()
        # Обе партии проверили до того, как на склад внесли результат замера.
        sample = Sample.objects.create(
            sample_no='OIL-02', batch=other, control_point=self.storage_point,
            sampled_at=timezone.now(), sampled_by=self.tech.employee,
        )
        self.new_report()
        self.new_report(sample=sample)
        self.login(self.otk)
        self.post('batch-releases/', {'batch_id': self.oil.pk, 'decision': 'release'})
        self.login(self.store)
        path = f'storage-locations/{self.loc_oil.pk}/measurements/'
        case = self.post(path, self.measurement_body(measured_at=measured_at))['nonconformity']
        self.assertCountEqual(case['batch_ids'], batch_ids)
        self.post(path, self.measurement_body(value='50'))

        self.login(self.tech)
        close = f"nonconformities/{case['id']}/close/"
        note = {'done_note': 'Условия восстановлены, партии проверены'}
        self.assertEqual(self.post(close, note, 409)['code'], 'RECHECK_REQUIRED')
        first = self.new_report()
        self.assertEqual(self.post(close, note, 409)['code'], 'RECHECK_REQUIRED')
        audit = AuditLog.objects.filter(
            object_type='nonconformity', object_id=case['id'], action='close',
        )
        self.assertFalse(audit.exists())
        self.login(self.otk)
        for batch_id in batch_ids:
            signals = self.get('nonconformities/', batch_id=batch_id, status='open')
            self.assertEqual(signals[0]['batch_id'], batch_id)
            self.assertCountEqual(signals[0]['batch_ids'], batch_ids)
            release = {'batch_id': batch_id, 'decision': 'release'}
            self.assertEqual(self.post('batch-releases/', release, 409)['code'], 'NONCONFORMITY_OPEN')

        self.login(self.tech)
        second = self.new_report(sample=sample)
        closed = self.post(close, note, 200)
        self.assertEqual(closed['status'], 'closed')
        self.assertIsNone(closed['batch_id'])
        self.assertCountEqual(closed['batch_ids'], batch_ids)
        changes = json.loads(audit.get().changes)
        self.assertCountEqual(changes['batch_ids'], batch_ids)
        self.assertCountEqual(changes['report_ids'], [first.pk, second.pk])
        self.login(self.otk)
        self.assertFalse(self.get(f'batches/{self.oil.pk}/release-decision/')['is_released'])
        for batch_id in batch_ids:
            self.post('batch-releases/', {'batch_id': batch_id, 'decision': 'release'})

    def test_backdated_storage_hold_requires_new_report_even_without_signal(self):
        self.login(self.tech)
        earlier = (timezone.now() - timedelta(hours=1)).isoformat()
        check = self.post(
            f'batches/{self.oil.pk}/storage-checks/', self.check_body(checked_at=earlier),
        )
        self.assertIsNone(check['nonconformity'])
        self.login(self.otk)
        lift = {'batch_id': self.oil.pk, 'decision': 'lift_hold'}
        error = self.post('batch-releases/', lift, expected=409)
        self.assertEqual(error['code'], 'RECHECK_REQUIRED')
        self.oil.refresh_from_db()
        self.assertEqual(self.oil.status, 'on_hold')

    def test_full_hold_lift_release_and_issue_flow(self):
        self.login(self.store)
        measurement = self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            self.measurement_body(value='78'),
        )
        case_id = measurement['nonconformity']['id']
        self.login(self.tech)
        self.new_report()
        check = self.post(
            f'batches/{self.oil.pk}/storage-checks/', self.check_body(decision='hold'),
        )
        self.assertIs(check['storage_check']['conditions_ok'], False)
        # Протокол оформлен после сигнала, но ещё до складского удержания.
        error = self.post(
            f'nonconformities/{case_id}/close/',
            {'done_note': 'Проверили масло'}, expected=409,
        )
        self.assertEqual(error['code'], 'RECHECK_REQUIRED')

        self.login(self.store)
        error = self.post(
            f'batches/{self.oil.pk}/issues/', self.issue_body(), expected=409,
        )
        self.assertEqual(error['code'], 'BATCH_ON_HOLD')

        self.login(self.store)
        self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            self.measurement_body(value='50'),
        )
        self.login(self.tech)
        self.new_report(value='50')
        fit = self.post(
            f'batches/{self.oil.pk}/storage-checks/', self.check_body(decision='fit'),
        )
        self.assertIs(fit['storage_check']['conditions_ok'], True)
        self.assertIs(fit['storage_check']['expiry_ok'], True)
        self.assertIsNone(fit['nonconformity'])
        self.assertEqual(fit['batch']['status'], 'on_hold')
        self.post(
            f'nonconformities/{case_id}/close/',
            {'done_note': 'Условия хранения восстановлены, повторный контроль пройден'},
            expected=200,
        )
        self.login(self.otk)
        self.post('batch-releases/', {'batch_id': self.oil.pk, 'decision': 'lift_hold'})
        self.post('batch-releases/', {'batch_id': self.oil.pk, 'decision': 'release'})
        self.oil.refresh_from_db()
        self.assertEqual(self.oil.status, 'in_storage')

        self.login(self.store)
        readiness = self.get(f'batches/{self.oil.pk}/movement-readiness/')
        self.assertEqual(readiness['allowed_operations'], ['relocation', 'issue'])
        first = self.post(
            f'batches/{self.oil.pk}/issues/', self.issue_body(quantity='5', order_ref='ЗД-1'),
        )
        self.assertEqual(first['batch']['status'], 'in_storage')
        self.assertEqual(first['storage_locations'][0]['status'], 'occupied')
        self.assertEqual(
            operations.batch_balance_rows(self.oil.pk)[self.loc_oil.pk], Decimal('7.000'),
        )
        second = self.post(
            f'batches/{self.oil.pk}/issues/', self.issue_body(quantity='7', order_ref='ЗД-2'),
        )
        self.assertEqual(second['batch']['status'], 'issued')
        self.assertEqual(second['storage_locations'][0]['status'], 'free')
        self.assertFalse(operations.batch_balance_rows(self.oil.pk))
        journal = self.get('stock-operations/', batch_id=self.oil.pk)
        self.assertEqual(
            [row['op_type'] for row in journal], ['placement', 'issue', 'issue'],
        )

    def test_relocation_and_stock_operation_journal(self):
        self.login(self.store)
        result = self.post(
            f'batches/{self.raw.pk}/relocations/',
            self.relocation_body(
                batch=self.raw, from_location=self.loc_raw, to_location=self.loc_raw_b,
            ),
        )
        operation = result['stock_operation']
        self.assertEqual(operation['op_type'], 'relocation')
        self.assertTrue(operation['op_no'].startswith('ПРМ-'))
        self.assertEqual(operation['from_location_id'], self.loc_raw.pk)
        self.assertEqual(operation['to_location_id'], self.loc_raw_b.pk)
        self.assertEqual(operation['order_ref'], 'ЗД-1')
        self.assertEqual(result['batch']['status'], 'in_storage')
        self.assertEqual({
            location['id']: location['status']
            for location in result['storage_locations']
        }, {self.loc_raw.pk: 'occupied', self.loc_raw_b.pk: 'occupied'})
        self.assertEqual(result['audit_log']['action'], 'create')
        self.assertEqual(result['audit_log']['changes']['op_type'], 'relocation')
        self.assertEqual(
            operations.batch_balance_rows(self.raw.pk),
            {self.loc_raw.pk: Decimal('6.000'), self.loc_raw_b.pk: Decimal('4.000')},
        )

        journal = self.get('stock-operations/', batch_id=self.raw.pk)
        self.assertEqual([row['op_type'] for row in journal], ['placement', 'relocation'])
        self.assertEqual(
            len(self.get('stock-operations/', location_id=self.loc_raw_b.pk)), 1,
        )
        self.assertEqual(self.get('stock-operations/', op_type='issue'), [])
        detail = self.get(f'stock-operations/{operation["id"]}/')
        self.assertEqual(detail['stock_operation'], operation)
        self.assertEqual(len(detail['audit_log']), 1)
        self.assertEqual(detail['audit_log'][0]['id'], result['audit_log']['id'])

        error = self.post(
            f'batches/{self.raw.pk}/relocations/',
            self.relocation_body(
                batch=self.raw, from_location=self.loc_raw, to_location=self.loc_raw,
                quantity='1',
            ),
            expected=409,
        )
        self.assertEqual(error['code'], 'SAME_LOCATION')
        error = self.post(
            f'batches/{self.raw.pk}/relocations/',
            self.relocation_body(
                batch=self.raw, from_location=self.loc_raw, to_location=self.loc_raw_b,
                quantity='99',
            ),
            expected=409,
        )
        self.assertEqual(error['code'], 'QUANTITY_EXCEEDS_BALANCE')
        error = self.post(
            f'batches/{self.raw.pk}/relocations/',
            self.relocation_body(
                batch=self.raw, from_location=self.loc_raw, to_location=self.loc_raw_small,
                quantity='6',
            ),
            expected=409,
        )
        self.assertEqual(error['code'], 'CAPACITY_EXCEEDED')
        error = self.post(
            f'batches/{self.raw.pk}/relocations/',
            self.relocation_body(
                batch=self.raw, from_location=self.loc_raw, to_location=self.loc_oil,
                quantity='1',
            ),
            expected=409,
        )
        self.assertEqual(error['code'], 'LOCATION_ITEM_MISMATCH')
        error = self.post(
            f'batches/{self.raw.pk}/relocations/',
            self.relocation_body(
                batch=self.raw, from_location=self.loc_raw, to_location=self.loc_raw_b,
                quantity='1', op_at=(timezone.now() - timedelta(days=1)).isoformat(),
            ),
            expected=409,
        )
        self.assertEqual(error['code'], 'CHRONOLOGY_ERROR')

    def test_issue_updates_balance_and_status(self):
        self.login(self.store)
        first = self.post(
            f'batches/{self.raw.pk}/issues/',
            self.issue_body(
                batch=self.raw, from_location=self.loc_raw, quantity='4', order_ref='ВЫД-1',
            ),
        )
        self.assertEqual(first['stock_operation']['op_type'], 'issue')
        self.assertTrue(first['stock_operation']['op_no'].startswith('ВП-'))
        self.assertEqual(first['batch']['status'], 'in_storage')
        self.assertEqual(first['stock_operation']['to_department_id'], self.production.pk)
        self.assertEqual(first['storage_locations'][0]['status'], 'occupied')
        self.assertEqual(
            operations.batch_balance_rows(self.raw.pk),
            {self.loc_raw.pk: Decimal('6.000')},
        )
        error = self.post(
            f'batches/{self.raw.pk}/issues/',
            self.issue_body(
                batch=self.raw, from_location=self.loc_raw, quantity='7', order_ref='ВЫД-2',
            ),
            expected=409,
        )
        self.assertEqual(error['code'], 'QUANTITY_EXCEEDS_BALANCE')
        second = self.post(
            f'batches/{self.raw.pk}/issues/',
            self.issue_body(
                batch=self.raw, from_location=self.loc_raw, quantity='6', order_ref='ВЫД-3',
            ),
        )
        self.assertEqual(second['batch']['status'], 'issued')
        self.assertEqual(second['storage_locations'][0]['status'], 'free')
        self.assertFalse(operations.batch_balance_rows(self.raw.pk))
        error = self.post(
            f'batches/{self.raw.pk}/issues/',
            self.issue_body(
                batch=self.raw, from_location=self.loc_raw, quantity='1', order_ref='ВЫД-4',
            ),
            expected=409,
        )
        self.assertEqual(error['code'], 'INVALID_STATUS_TRANSITION')

    def test_oil_requires_release_for_movement(self):
        oil = Batch.objects.create(
            batch_no='OIL-NO-RELEASE', item=self.item, quantity=Decimal('5'),
            created_at=timezone.now(), department=self.warehouse,
            expiry_date=timezone.localdate(timezone=MOSCOW) + timedelta(days=365),
            status='in_storage',
        )
        location = StorageLocation.objects.create(
            code='OIL-NR', name='Склад масла без выпуска', location_type='ячейка',
            department=self.warehouse, capacity=Decimal('100'), capacity_unit='л',
            status='occupied',
        )
        StockOperation.objects.create(
            op_no='РЗМ-OIL-NR', op_type='placement', op_at=timezone.now() - timedelta(hours=1),
            batch=oil, quantity=Decimal('5'), to_location=location,
            employee=self.store.employee,
        )
        self.login(self.store)
        readiness = self.get(f'batches/{oil.pk}/movement-readiness/')
        self.assertIsNone(readiness['batch_release'])
        self.assertIn('RELEASE_REQUIRED', readiness['reasons'])
        self.assertEqual(readiness['allowed_operations'], [])
        error = self.post(
            f'batches/{oil.pk}/issues/',
            self.issue_body(batch=oil, from_location=location, quantity='1'),
            expected=409,
        )
        self.assertEqual(error['code'], 'RELEASE_REQUIRED')

    def test_p3_hold_blocks_issue(self):
        self.login(self.otk)
        self.post('batch-releases/', {
            'batch_id': self.oil.pk, 'decision': 'hold', 'reason': 'Проверка партии',
        })
        self.login(self.store)
        error = self.post(
            f'batches/{self.oil.pk}/issues/', self.issue_body(), expected=409,
        )
        self.assertEqual(error['code'], 'BATCH_ON_HOLD')

    def test_permissions_and_active_employee(self):
        self.client.credentials()
        for path in (
            'storage-norms/',
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            f'batches/{self.oil.pk}/storage-checks/',
            f'batches/{self.oil.pk}/movement-readiness/',
            'stock-operations/',
        ):
            with self.subTest(path=path):
                self.assertEqual(
                    self.client.get('/api/v1/' + path).status_code, 401,
                )
        visitor = get_user_model().objects.create_user(username='visitor')
        self.login(visitor)
        for path in (
            'storage-norms/',
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            f'batches/{self.oil.pk}/storage-checks/',
            f'batches/{self.oil.pk}/movement-readiness/',
            'stock-operations/',
        ):
            with self.subTest(path=path):
                self.assertEqual(
                    self.client.get('/api/v1/' + path).status_code, 403,
                )

        self.login(self.store)
        self.post(
            f'batches/{self.oil.pk}/storage-checks/', self.check_body(decision='fit'),
            expected=403,
        )
        self.login(self.tech)
        self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            self.measurement_body(), expected=403,
        )
        self.post(
            f'batches/{self.raw.pk}/relocations/',
            self.relocation_body(
                batch=self.raw, from_location=self.loc_raw, to_location=self.loc_raw_b,
            ),
            expected=403,
        )
        self.post(
            f'batches/{self.raw.pk}/issues/',
            self.issue_body(batch=self.raw, from_location=self.loc_raw), expected=403,
        )
        self.get('storage-norms/')
        self.get(f'batches/{self.oil.pk}/storage-checks/')
        self.post(
            f'batches/{self.oil.pk}/admission-checks/',
            {'checked_at': self.now(), 'decision': 'admitted'}, expected=403,
        )

        self.store.employee.is_active = False
        self.store.employee.save(update_fields=['is_active'])
        self.login(self.store)
        self.get(f'storage-locations/{self.loc_oil.pk}/measurements/')
        self.post(
            f'batches/{self.raw.pk}/issues/',
            self.issue_body(batch=self.raw, from_location=self.loc_raw), expected=403,
        )

    def test_idempotency(self):
        self.login(self.store)
        key = str(uuid4())
        body = self.measurement_body(value='78')
        first = self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/', body,
            HTTP_IDEMPOTENCY_KEY=key,
        )
        second = self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/', body,
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first, second)
        self.assertEqual(Measurement.objects.count(), 1)
        self.assertEqual(Nonconformity.objects.count(), 1)
        conflict = self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/',
            self.measurement_body(value='50'), expected=409,
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(conflict['code'], 'IDEMPOTENCY_CONFLICT')
        self.post(
            f'storage-locations/{self.loc_oil.pk}/measurements/', body,
            expected=400, HTTP_IDEMPOTENCY_KEY='bad',
        )

        self.login(self.tech)
        key = str(uuid4())
        body = self.check_body(decision='hold')
        first = self.post(
            f'batches/{self.oil.pk}/storage-checks/', body, HTTP_IDEMPOTENCY_KEY=key,
        )
        second = self.post(
            f'batches/{self.oil.pk}/storage-checks/', body, HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first, second)
        self.assertEqual(StorageCheck.objects.count(), 1)

        self.login(self.store)
        key = str(uuid4())
        body = self.relocation_body(
            batch=self.raw, from_location=self.loc_raw, to_location=self.loc_raw_b,
        )
        first = self.post(
            f'batches/{self.raw.pk}/relocations/', body, HTTP_IDEMPOTENCY_KEY=key,
        )
        second = self.post(
            f'batches/{self.raw.pk}/relocations/', body, HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first, second)
        self.assertEqual(StockOperation.objects.filter(op_type='relocation').count(), 1)

        key = str(uuid4())
        body = self.issue_body(
            batch=self.raw, from_location=self.loc_raw, quantity='1', order_ref='ВЫД-1',
        )
        first = self.post(
            f'batches/{self.raw.pk}/issues/', body, HTTP_IDEMPOTENCY_KEY=key,
        )
        second = self.post(
            f'batches/{self.raw.pk}/issues/', body, HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first, second)
        self.assertEqual(StockOperation.objects.filter(op_type='issue').count(), 1)

    def test_rollback_on_failed_audit(self):
        with patch.object(AuditLog.objects, 'create', side_effect=RuntimeError('audit failed')):
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                operations.record_storage_measurement(
                    location=self.loc_oil, employee=self.store.employee,
                    indicator=self.indicator, control_point=self.storage_point,
                    measured_at=timezone.now(), value_num=Decimal('78'),
                )
            self.assertFalse(Measurement.objects.exists())
            self.assertFalse(Nonconformity.objects.exists())
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                operations.register_storage_control(
                    batch_id=self.oil.pk, employee=self.tech.employee,
                    checked_at=timezone.now(), decision='hold',
                )
            self.oil.refresh_from_db()
            self.assertEqual(self.oil.status, 'in_storage')
            self.assertFalse(StorageCheck.objects.exists())
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                operations.relocate_batch(
                    batch_id=self.raw.pk, employee=self.store.employee,
                    from_location=self.loc_raw, to_location=self.loc_raw_b,
                    quantity=Decimal('4'), op_at=timezone.now(), order_ref='ЗД-1',
                )
            self.loc_raw.refresh_from_db()
            self.loc_raw_b.refresh_from_db()
            self.assertEqual(self.loc_raw.status, 'occupied')
            self.assertEqual(self.loc_raw_b.status, 'free')
            self.assertFalse(StockOperation.objects.filter(op_type='relocation').exists())
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                operations.issue_batch(
                    batch_id=self.raw.pk, employee=self.store.employee,
                    from_location=self.loc_raw, to_department=self.production,
                    quantity=Decimal('1'), op_at=timezone.now(), order_ref='ВЫД-1',
                )
            self.raw.refresh_from_db()
            self.assertEqual(self.raw.status, 'in_storage')
            self.loc_raw.refresh_from_db()
            self.assertEqual(self.loc_raw.status, 'occupied')
            self.assertFalse(StockOperation.objects.filter(op_type='issue').exists())

    def test_filters_validation_and_not_found(self):
        self.login(self.store)
        self.get('storage-norms/', 400, item_id='x')
        self.get(
            f'storage-locations/{self.loc_oil.pk}/measurements/', 400, date_from='bad',
        )
        self.get(
            f'storage-locations/{self.loc_oil.pk}/measurements/', 400,
            date_from='2026-12-10', date_to='2026-12-01',
        )
        self.get('storage-locations/999999/measurements/', 404)
        self.get(f'batches/{self.oil.pk}/storage-checks/', 400, check_type='other')
        self.get('batches/999999/storage-checks/', 404)
        self.get('batches/999999/movement-readiness/', 404)
        self.get('stock-operations/', 400, op_type='bad')
        self.get('stock-operations/', 400, date_from='bad')
        self.get(
            'stock-operations/', 400, date_from='2026-12-10', date_to='2026-12-01',
        )
        self.get('stock-operations/999999/', 404)
        self.login(self.tech)
        self.post(
            f'batches/{self.oil.pk}/storage-checks/', self.check_body(decision='bad'),
            expected=400,
        )
        self.post(
            'batches/999999/storage-checks/', self.check_body(decision='fit'), expected=404,
        )
        self.login(self.store)
        self.post(
            f'batches/{self.raw.pk}/relocations/',
            {
                'order_ref': 'ЗД-1', 'from_location_id': self.loc_raw.pk,
                'to_location_id': self.loc_raw_b.pk, 'quantity': '0',
                'op_at': self.now(),
            },
            expected=400,
        )
        self.post(
            f'batches/{self.raw.pk}/relocations/',
            {
                'order_ref': 'ЗД-1', 'from_location_id': 999999,
                'to_location_id': self.loc_raw_b.pk, 'quantity': '1',
                'op_at': self.now(),
            },
            expected=400,
        )
        self.post(
            'batches/999999/relocations/',
            self.relocation_body(
                batch=self.raw, from_location=self.loc_raw, to_location=self.loc_raw_b,
            ),
            expected=404,
        )
        self.post(
            f'batches/{self.raw.pk}/issues/',
            {
                'order_ref': 'ЗД-1', 'from_location_id': self.loc_raw.pk,
                'to_department_id': 999999, 'quantity': '1', 'op_at': self.now(),
            },
            expected=400,
        )

    def test_storage_control_group_permissions(self):
        action = Group.objects.get(name='Приёмка и размещение')
        control = Group.objects.get(name='Контроль хранения')
        reader = Group.objects.get(name='Просмотр склада')
        self.assertTrue(control.permissions.filter(codename='control_storagecheck').exists())
        self.assertTrue(control.permissions.filter(codename='view_storagecheck').exists())
        self.assertFalse(action.permissions.filter(codename='control_storagecheck').exists())
        self.assertFalse(reader.permissions.filter(codename='control_storagecheck').exists())
        self.assertFalse(control.permissions.filter(codename='add_stockoperation').exists())
