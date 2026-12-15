from datetime import UTC, datetime
from decimal import Decimal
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

from core.models import AuditLog, Batch, BatchTransfer, Department, Item
from quality.laboratory import add_result, sign_report
from quality.models import ControlPoint, Indicator, IndicatorNorm, Sample, TestReport

from . import operations
from .models import StockOperation, StorageCheck, StorageLocation


@override_settings(DEBUG=True)
class StorageAcceptanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_core', stdout=StringIO())
        users = get_user_model().objects
        cls.store = users.get(username='core_store')
        cls.tech = users.get(username='core_technologist')
        cls.mechanic = users.get(username='core_mechanic')
        cls.store.groups.add(Group.objects.get(name='Приёмка и размещение'))
        cls.mechanic.groups.add(Group.objects.get(name='Приёмка и размещение'))

        cls.warehouse = Department.objects.get(code='CORE-STORE')
        cls.production = Department.objects.get(code='CORE-PROD')
        cls.batch = Batch.objects.get(batch_no='CORE-OIL-01')
        cls.act = BatchTransfer.objects.get(act_no='CORE-ACT-01')
        cls.act.received_by = None
        cls.act.received_at = None
        cls.act.save(update_fields=['received_by', 'received_at'])
        cls.batch.status = 'transferred'
        cls.batch.department = cls.production
        cls.batch.expiry_date = None
        cls.batch.save(update_fields=['status', 'department', 'expiry_date'])
        cls.item = Item.objects.get(pk=cls.batch.item_id)
        cls.item.shelf_life_days = 365
        cls.item.save(update_fields=['shelf_life_days'])
        cls.batch.item = cls.item
        cls.location = StorageLocation.objects.create(
            code='STORE-A-01', name='Склад масла, ячейка 01', location_type='ячейка',
            department=cls.warehouse, capacity=Decimal('100'), capacity_unit='л', status='free',
        )
        cls.point = ControlPoint.objects.create(code='IN', name='Приёмка')
        cls.indicator = Indicator.objects.create(
            code='TEMP', name='Температура', unit='°C', indicator_type='physical',
        )
        IndicatorNorm.objects.create(
            item=cls.item, indicator=cls.indicator, control_point=cls.point,
            min_value=0, max_value=20,
        )
        cls.sample = Sample.objects.create(
            sample_no='S-OIL', batch=cls.batch, control_point=cls.point,
            sampled_at=timezone.now(), sampled_by=cls.tech.employee,
        )

    def setUp(self):
        self.login(self.store)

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

    def make_report(self, *, value=20, sign=True, sample=None):
        report = TestReport.objects.create(
            report_no=f'TR-{uuid4().hex[:12]}', sample=sample or self.sample,
            tested_on=datetime(2026, 9, 10, tzinfo=UTC).date(),
            tester=self.tech.employee, report_type='laboratory',
        )
        add_result(
            report_id=report.pk, indicator=self.indicator, value_num=value,
            employee=self.tech.employee,
        )
        if sign:
            return sign_report(report_id=report.pk, employee=self.tech.employee)
        return report

    def other_batch_report(self):
        other = Batch.objects.get(batch_no='CORE-SEED-01')
        sample = Sample.objects.create(
            sample_no=f'S-{uuid4().hex[:8]}', batch=other, control_point=self.point,
            sampled_at=timezone.now(), sampled_by=self.tech.employee,
        )
        return TestReport.objects.create(
            report_no=f'TR-{uuid4().hex[:12]}', sample=sample,
            tested_on=datetime(2026, 9, 10, tzinfo=UTC).date(),
            tester=self.tech.employee, report_type='laboratory', status='signed',
            conclusion='соответствует', checked_by=self.tech.employee,
        )

    def receive(self, headers=None, **overrides):
        data = {'received_at': '2026-09-10T11:00:00Z', **overrides}
        return self.post(f'incoming-transfers/{self.act.pk}/receive/', data, 200, **(headers or {}))

    def admit(self, report=None, **overrides):
        data = {
            'test_report_id': (report or self.make_report()).pk,
            'checked_at': '2026-09-10T12:00:00Z',
            'decision': 'admitted',
            **overrides,
        }
        return self.post(f'batches/{self.batch.pk}/admission-checks/', data, 201)

    def receipt(self, **overrides):
        data = {
            'transfer_id': self.act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
            **overrides,
        }
        return self.post(f'batches/{self.batch.pk}/receipt/', data, 201)

    def test_full_acceptance_and_placement_flow(self):
        listed = self.get('incoming-transfers/')
        self.assertEqual(len(listed), 1)
        details = listed[0]
        self.assertEqual(details['batch_transfer']['id'], self.act.pk)
        self.assertEqual(details['batch_transfer']['act_no'], 'CORE-ACT-01')
        self.assertEqual(details['batch']['batch_no'], 'CORE-OIL-01')
        self.assertEqual(details['batch']['status'], 'transferred')
        self.assertEqual(details['item']['shelf_life_days'], 365)
        seed_batch = Batch.objects.get(batch_no='CORE-SEED-01')
        self.assertEqual(details['batch_links'], [
            {'source_batch_id': seed_batch.pk, 'result_batch_id': self.batch.pk},
        ])
        self.assertEqual(
            self.get('incoming-transfers/', received='false', item_id=self.item.pk), [details],
        )
        self.assertEqual(self.get('incoming-transfers/', received='true'), [])
        self.assertEqual(self.get(f'incoming-transfers/{self.act.pk}/'), details)

        received = self.receive()
        self.assertEqual(received['batch_transfer']['received_by_id'], self.store.employee.pk)
        self.assertEqual(received['batch_transfer']['received_at'], '2026-09-10T11:00:00Z')
        self.assertEqual(received['batch']['status'], 'on_control')
        self.assertEqual(self.get('incoming-transfers/', received='false'), [])
        self.assertEqual(self.get('incoming-transfers/', received='true'), [received])

        admitted = self.admit()
        check = admitted['storage_check']
        self.assertEqual(check['check_type'], 'admission')
        self.assertEqual(check['decision'], 'admitted')
        self.assertEqual(check['checked_by_id'], self.store.employee.pk)
        self.assertEqual(check['test_report_id'], TestReport.objects.get().pk)
        self.assertEqual(check['conditions_ok'], None)
        self.assertEqual(check['expiry_ok'], None)
        self.assertEqual(admitted['batch']['status'], 'on_control')

        receipt = self.receipt()
        operation = receipt['stock_operation']
        self.assertEqual(operation['op_type'], 'receipt')
        self.assertTrue(operation['op_no'].startswith('ПП-'))
        self.assertEqual(operation['employee_id'], self.store.employee.pk)
        self.assertEqual(operation['transfer_id'], self.act.pk)
        self.assertEqual(receipt['batch']['expiry_date'], '2027-09-10')
        self.assertEqual(receipt['batch']['department_id'], self.warehouse.pk)
        self.assertEqual(receipt['batch']['status'], 'in_storage')
        self.assertEqual(receipt['item']['id'], self.item.pk)

        placement = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': self.location.pk, 'quantity': '12.000',
            'op_at': '2026-09-10T13:00:00Z',
        })
        placement_op = placement['stock_operation']
        self.assertEqual(placement_op['op_type'], 'placement')
        self.assertTrue(placement_op['op_no'].startswith('РЗМ-'))
        self.assertEqual(placement_op['to_location_id'], self.location.pk)
        self.assertEqual(placement_op['employee_id'], self.store.employee.pk)
        self.assertEqual(placement['storage_location']['status'], 'occupied')
        self.assertEqual(placement['batch']['status'], 'in_storage')

        occupied = self.get('storage-locations/', status='occupied')
        self.assertEqual([row['id'] for row in occupied], [self.location.pk])
        self.assertEqual(self.get('storage-locations/', status='free'), [])
        self.assertEqual(
            [row['id'] for row in self.get(
                'storage-locations/', department_id=self.warehouse.pk, location_type='ячейка',
            )],
            [self.location.pk],
        )
        self.assertEqual(self.get('storage-locations/', location_type='ёмкость'), [])

        location = self.get(f'storage-locations/{self.location.pk}/')
        self.assertEqual(location['storage_location']['status'], 'occupied')
        self.assertEqual(location['balances'], [{
            'batch_id': self.batch.pk, 'location_id': self.location.pk, 'quantity': '12.000',
        }])
        batch = location['batches'][0]
        self.assertEqual(batch['batch_no'], 'CORE-OIL-01')
        self.assertEqual(batch['quantity'], '12.000')
        self.assertEqual(batch['expiry_date'], '2027-09-10')
        self.assertEqual(batch['status'], 'in_storage')
        self.assertEqual(batch['department_id'], self.warehouse.pk)

        batch_card = self.get(f'batches/{self.batch.pk}/')
        self.assertEqual(batch_card['expiry_date'], '2027-09-10')
        self.assertEqual(batch_card['status'], 'in_storage')
        events = AuditLog.objects.filter(user=self.store).order_by('id')
        self.assertEqual(
            list(events.values_list('object_type', 'action')),
            [
                ('batch_transfer', 'receive'), ('storage_check', 'admission'),
                ('stock_operation', 'receipt'), ('stock_operation', 'placement'),
            ],
        )

    def test_rejection_and_failed_reports_block_storage(self):
        self.receive()
        self.post(f'batches/{self.batch.pk}/admission-checks/', {
            'checked_at': '2026-09-10T12:00:00Z', 'decision': 'admitted',
        }, 409)
        draft = self.make_report(sign=False)
        error = self.post(f'batches/{self.batch.pk}/admission-checks/', {
            'test_report_id': draft.pk, 'checked_at': '2026-09-10T12:00:00Z',
            'decision': 'admitted',
        }, 409)
        self.assertEqual(error['code'], 'REPORT_NOT_SIGNED')
        negative = self.make_report(value=20.0001)
        self.assertEqual(negative.conclusion, 'не соответствует')
        error = self.post(f'batches/{self.batch.pk}/admission-checks/', {
            'test_report_id': negative.pk, 'checked_at': '2026-09-10T12:00:00Z',
            'decision': 'admitted',
        }, 409)
        self.assertEqual(error['code'], 'REPORT_FAILED')
        error = self.post(f'batches/{self.batch.pk}/admission-checks/', {
            'test_report_id': self.other_batch_report().pk,
            'checked_at': '2026-09-10T12:00:00Z', 'decision': 'admitted',
        }, 409)
        self.assertEqual(error['code'], 'REPORT_MISMATCH')

        rejected = self.post(f'batches/{self.batch.pk}/admission-checks/', {
            'test_report_id': negative.pk, 'checked_at': '2026-09-10T12:00:00Z',
            'decision': 'rejected', 'note': 'Не соответствует показателям',
        })
        self.assertEqual(rejected['storage_check']['decision'], 'rejected')
        self.assertEqual(rejected['storage_check']['note'], 'Не соответствует показателям')
        self.assertEqual(rejected['batch']['status'], 'rejected')
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'rejected')
        self.post(f'batches/{self.batch.pk}/receipt/', {
            'transfer_id': self.act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
        }, 409)
        self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': self.location.pk, 'quantity': '12.000',
            'op_at': '2026-09-10T13:00:00Z',
        }, 409)
        self.assertFalse(StockOperation.objects.exists())
        self.assertEqual(StorageCheck.objects.count(), 1)

    def test_rejection_allows_no_report_and_requires_received_batch(self):
        self.post(f'batches/{self.batch.pk}/admission-checks/', {
            'test_report_id': self.make_report().pk, 'checked_at': '2026-09-10T12:00:00Z',
            'decision': 'rejected',
        }, 409)
        self.receive()
        rejected = self.post(f'batches/{self.batch.pk}/admission-checks/', {
            'checked_at': '2026-09-10T11:30:00Z', 'decision': 'rejected',
        }, 201)
        self.assertEqual(rejected['storage_check']['test_report_id'], None)
        self.assertEqual(rejected['batch']['status'], 'rejected')

    def test_receive_conflicts_chronology_and_department(self):
        self.login(self.mechanic)
        error = self.post(f'incoming-transfers/{self.act.pk}/receive/', {
            'received_at': '2026-09-10T11:00:00Z',
        }, 409)
        self.assertEqual(error['code'], 'TRANSFER_WRONG_DEPARTMENT')
        self.login(self.store)
        error = self.post(f'incoming-transfers/{self.act.pk}/receive/', {
            'received_at': '2026-09-10T09:59:59Z',
        }, 409)
        self.assertEqual(error['code'], 'CHRONOLOGY_ERROR')
        self.post(f'incoming-transfers/{self.act.pk}/receive/', {}, 400)
        self.post(f'incoming-transfers/{self.act.pk}/receive/', {
            'received_at': 'not-a-date',
        }, 400)
        self.receive()
        error = self.post(f'incoming-transfers/{self.act.pk}/receive/', {
            'received_at': '2026-09-10T11:10:00Z',
        }, 409)
        self.assertEqual(error['code'], 'TRANSFER_ALREADY_RECEIVED')
        self.act.refresh_from_db()
        self.assertEqual(self.act.received_by, self.store.employee)
        self.assertEqual(self.act.received_at, datetime(2026, 9, 10, 11, tzinfo=UTC))
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'on_control')

    def test_receipt_requires_admission_and_limits(self):
        self.receive()
        error = self.post(f'batches/{self.batch.pk}/receipt/', {
            'transfer_id': self.act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
        }, 409)
        self.assertEqual(error['code'], 'ADMISSION_REQUIRED')
        self.admit()
        error = self.post(f'batches/{self.batch.pk}/receipt/', {
            'transfer_id': self.act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T11:59:59Z',
        }, 409)
        self.assertEqual(error['code'], 'CHRONOLOGY_ERROR')
        self.post(f'batches/{self.batch.pk}/receipt/', {
            'transfer_id': self.act.pk, 'quantity': '0', 'op_at': '2026-09-10T12:30:00Z',
        }, 400)
        error = self.post(f'batches/{self.batch.pk}/receipt/', {
            'transfer_id': self.act.pk, 'quantity': '12.001', 'op_at': '2026-09-10T12:30:00Z',
        }, 409)
        self.assertEqual(error['code'], 'QUANTITY_EXCEEDS_ACT')
        other_batch = Batch.objects.get(batch_no='CORE-GRAPE-01')
        other_act = BatchTransfer.objects.create(
            act_no='OTHER-ACT', batch=other_batch, quantity=1,
            from_department=self.production, to_department=self.warehouse,
            transferred_by=self.tech.employee, transferred_at=datetime(2026, 9, 10, 10, tzinfo=UTC),
        )
        error = self.post(f'batches/{self.batch.pk}/receipt/', {
            'transfer_id': other_act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
        }, 409)
        self.assertEqual(error['code'], 'TRANSFER_MISMATCH')
        Item.objects.filter(pk=self.item.pk).update(shelf_life_days=None)
        error = self.post(f'batches/{self.batch.pk}/receipt/', {
            'transfer_id': self.act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
        }, 409)
        self.assertEqual(error['code'], 'SHELF_LIFE_REQUIRED')
        Item.objects.filter(pk=self.item.pk).update(shelf_life_days=365)
        self.assertTrue(self.receipt()['stock_operation']['op_no'].startswith('ПП-'))
        error = self.post(f'batches/{self.batch.pk}/receipt/', {
            'transfer_id': self.act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
        }, 409)
        self.assertEqual(error['code'], 'ALREADY_RECEIVED')

    def test_placement_requires_receipt_remainder_capacity_and_location_fit(self):
        self.receive()
        self.admit()
        error = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': self.location.pk, 'quantity': '1.000',
            'op_at': '2026-09-10T12:20:00Z',
        }, 409)
        self.assertEqual(error['code'], 'INVALID_STATUS_TRANSITION')
        self.receipt()

        small = StorageLocation.objects.create(
            code='STORE-A-02', name='Малая ячейка', location_type='ячейка',
            department=self.warehouse, capacity=Decimal('5'), capacity_unit='л', status='free',
        )
        error = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': small.pk, 'quantity': '6.000', 'op_at': '2026-09-10T13:00:00Z',
        }, 409)
        self.assertEqual(error['code'], 'CAPACITY_EXCEEDED')
        wrong_department = StorageLocation.objects.create(
            code='PROD-A-01', name='Цеховая ячейка', location_type='ячейка',
            department=self.production, capacity=Decimal('100'), capacity_unit='л', status='free',
        )
        error = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': wrong_department.pk, 'quantity': '1.000',
            'op_at': '2026-09-10T13:00:00Z',
        }, 409)
        self.assertEqual(error['code'], 'LOCATION_DEPARTMENT_MISMATCH')
        wrong_unit = StorageLocation.objects.create(
            code='STORE-A-03', name='Ячейка в кг', location_type='ячейка',
            department=self.warehouse, capacity=Decimal('100'), capacity_unit='кг', status='free',
        )
        error = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': wrong_unit.pk, 'quantity': '1.000',
            'op_at': '2026-09-10T13:00:00Z',
        }, 409)
        self.assertEqual(error['code'], 'LOCATION_UNIT_MISMATCH')
        mixed = StorageLocation.objects.create(
            code='STORE-A-04', name='Общая ячейка', location_type='ячейка',
            department=self.warehouse, capacity=Decimal('100'), capacity_unit='кг', status='occupied',
        )
        seed_batch = Batch.objects.get(batch_no='CORE-SEED-01')
        StockOperation.objects.create(
            op_no='SEED-PLACED', op_type='placement', op_at=datetime(2026, 9, 10, 12, 45, tzinfo=UTC),
            batch=seed_batch, quantity=Decimal('1'), to_location=mixed,
            employee=self.store.employee,
        )
        error = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': mixed.pk, 'quantity': '1.000', 'op_at': '2026-09-10T13:00:00Z',
        }, 409)
        self.assertEqual(error['code'], 'LOCATION_ITEM_MISMATCH')

        error = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': self.location.pk, 'quantity': '13.000',
            'op_at': '2026-09-10T13:00:00Z',
        }, 409)
        self.assertEqual(error['code'], 'QUANTITY_EXCEEDS_REMAINDER')
        error = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': self.location.pk, 'quantity': '1.000',
            'op_at': '2026-09-10T12:29:59Z',
        }, 409)
        self.assertEqual(error['code'], 'CHRONOLOGY_ERROR')
        first = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': self.location.pk, 'quantity': '5.000',
            'op_at': '2026-09-10T13:00:00Z',
        })
        self.assertEqual(first['storage_location']['status'], 'occupied')
        self.assertEqual(first['batch']['status'], 'in_storage')
        error = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': self.location.pk, 'quantity': '8.000',
            'op_at': '2026-09-10T13:10:00Z',
        }, 409)
        self.assertEqual(error['code'], 'QUANTITY_EXCEEDS_REMAINDER')
        self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': self.location.pk, 'quantity': '7.000',
            'op_at': '2026-09-10T13:10:00Z',
        })
        error = self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': self.location.pk, 'quantity': '1.000',
            'op_at': '2026-09-10T13:20:00Z',
        }, 409)
        self.assertEqual(error['code'], 'NO_UNPLACED_STOCK')
        details = self.get(f'storage-locations/{self.location.pk}/')
        self.assertEqual(details['balances'], [{
            'batch_id': self.batch.pk, 'location_id': self.location.pk, 'quantity': '12.000',
        }])
        self.assertEqual(operations.unplaced_quantity(self.batch.pk), Decimal('0'))

    def test_admission_chronology_and_status(self):
        self.receive()
        draft = self.make_report(sign=False)
        error = self.post(f'batches/{self.batch.pk}/admission-checks/', {
            'test_report_id': draft.pk, 'checked_at': '2026-09-10T10:59:59Z',
            'decision': 'admitted',
        }, 409)
        self.assertEqual(error['code'], 'CHRONOLOGY_ERROR')
        other = Batch.objects.get(batch_no='CORE-GRAPE-01')
        error = self.post(f'batches/{other.pk}/admission-checks/', {
            'test_report_id': draft.pk, 'checked_at': '2026-09-10T12:00:00Z',
            'decision': 'admitted',
        }, 409)
        self.assertEqual(error['code'], 'INVALID_STATUS_TRANSITION')
        self.assertEqual(StorageCheck.objects.count(), 0)

    def test_idempotency_keys_and_conflicts(self):
        headers = {'HTTP_IDEMPOTENCY_KEY': str(uuid4())}
        received = self.receive(headers=headers)
        self.assertEqual(self.receive(headers=headers), received)
        self.assertEqual(self.post(f'incoming-transfers/{self.act.pk}/receive/', {
            'received_at': '2026-09-10T11:05:00Z',
        }, 409, **headers)['code'], 'IDEMPOTENCY_CONFLICT')
        self.post(f'incoming-transfers/{self.act.pk}/receive/', {
            'received_at': '2026-09-10T11:00:00Z',
        }, 400, HTTP_IDEMPOTENCY_KEY='bad')
        self.assertEqual(AuditLog.objects.filter(action='receive').count(), 1)

        report = self.make_report()
        admission_headers = {'HTTP_IDEMPOTENCY_KEY': str(uuid4())}
        admission_body = {
            'test_report_id': report.pk, 'checked_at': '2026-09-10T12:00:00Z',
            'decision': 'admitted',
        }
        admitted = self.post(
            f'batches/{self.batch.pk}/admission-checks/', admission_body, 201, **admission_headers,
        )
        self.assertEqual(
            self.post(
                f'batches/{self.batch.pk}/admission-checks/', admission_body, 201,
                **admission_headers,
            ),
            admitted,
        )
        self.assertEqual(StorageCheck.objects.count(), 1)
        self.assertEqual(self.post(
            f'batches/{self.batch.pk}/admission-checks/', {
                'checked_at': '2026-09-10T12:00:00Z', 'decision': 'rejected',
            }, 409, **headers,
        )['code'], 'IDEMPOTENCY_CONFLICT')

        receipt_headers = {'HTTP_IDEMPOTENCY_KEY': str(uuid4())}
        receipt_body = {
            'transfer_id': self.act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
        }
        receipt = self.post(f'batches/{self.batch.pk}/receipt/', receipt_body, 201, **receipt_headers)
        self.assertEqual(
            self.post(f'batches/{self.batch.pk}/receipt/', receipt_body, 201, **receipt_headers),
            receipt,
        )
        self.assertEqual(StockOperation.objects.filter(op_type='receipt').count(), 1)

        placement_headers = {'HTTP_IDEMPOTENCY_KEY': str(uuid4())}
        placement_body = {
            'to_location_id': self.location.pk, 'quantity': '12.000',
            'op_at': '2026-09-10T13:00:00Z',
        }
        placed = self.post(
            f'batches/{self.batch.pk}/placements/', placement_body, 201, **placement_headers,
        )
        self.assertEqual(
            self.post(
                f'batches/{self.batch.pk}/placements/', placement_body, 201, **placement_headers,
            ),
            placed,
        )
        self.assertEqual(StockOperation.objects.filter(op_type='placement').count(), 1)
        self.assertEqual(
            AuditLog.objects.filter(
                object_type__in=('batch_transfer', 'storage_check', 'stock_operation'),
            ).count(),
            4,
        )

    def test_rollback_on_failed_audit(self):
        report = self.make_report()
        at = datetime(2026, 9, 10, 11, tzinfo=UTC)
        employee = self.store.employee

        def fail_audit():
            return patch.object(AuditLog.objects, 'create', side_effect=RuntimeError('audit failed'))

        with fail_audit():
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                operations.receive_transfer(
                    transfer_id=self.act.pk, employee=employee, received_at=at,
                )
        self.act.refresh_from_db()
        self.batch.refresh_from_db()
        self.assertIsNone(self.act.received_at)
        self.assertIsNone(self.act.received_by_id)
        self.assertEqual(self.batch.status, 'transferred')
        self.assertFalse(AuditLog.objects.filter(object_type='batch_transfer').exists())

        operations.receive_transfer(transfer_id=self.act.pk, employee=employee, received_at=at)
        with fail_audit():
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                operations.register_admission_check(
                    batch_id=self.batch.pk, employee=employee, test_report=report,
                    checked_at=datetime(2026, 9, 10, 12, tzinfo=UTC), decision='admitted',
                )
        self.assertEqual(StorageCheck.objects.count(), 0)
        self.assertFalse(AuditLog.objects.filter(object_type='storage_check').exists())
        operations.register_admission_check(
            batch_id=self.batch.pk, employee=employee, test_report=report,
            checked_at=datetime(2026, 9, 10, 12, tzinfo=UTC), decision='admitted',
        )
        with fail_audit():
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                operations.register_receipt(
                    batch_id=self.batch.pk, employee=employee, transfer=self.act,
                    quantity=Decimal('12.000'), op_at=datetime(2026, 9, 10, 12, 30, tzinfo=UTC),
                )
        self.assertEqual(StockOperation.objects.count(), 0)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'on_control')
        self.assertIsNone(self.batch.expiry_date)
        operations.register_receipt(
            batch_id=self.batch.pk, employee=employee, transfer=self.act,
            quantity=Decimal('12.000'), op_at=datetime(2026, 9, 10, 12, 30, tzinfo=UTC),
        )
        with fail_audit():
            with self.assertRaisesMessage(RuntimeError, 'audit failed'):
                operations.place_batch(
                    batch_id=self.batch.pk, employee=employee, to_location=self.location,
                    quantity=Decimal('12.000'), op_at=datetime(2026, 9, 10, 13, tzinfo=UTC),
                )
        self.assertEqual(StockOperation.objects.filter(op_type='placement').count(), 0)
        self.location.refresh_from_db()
        self.assertEqual(self.location.status, 'free')
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'in_storage')

    def test_permissions_and_active_employee(self):
        self.client.credentials()
        self.get('incoming-transfers/', 401)
        self.get('storage-locations/', 401)
        self.post(f'incoming-transfers/{self.act.pk}/receive/', {
            'received_at': '2026-09-10T11:00:00Z',
        }, 401)

        visitor = get_user_model().objects.create_user(username='visitor')
        self.login(visitor)
        for path in (
            'incoming-transfers/', f'incoming-transfers/{self.act.pk}/',
            'storage-locations/', f'storage-locations/{self.location.pk}/',
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get('/api/v1/' + path).status_code, 403)
        for path, body in [
            (f'incoming-transfers/{self.act.pk}/receive/', {'received_at': '2026-09-10T11:00:00Z'}),
            (f'batches/{self.batch.pk}/admission-checks/', {
                'checked_at': '2026-09-10T12:00:00Z', 'decision': 'admitted',
            }),
            (f'batches/{self.batch.pk}/receipt/', {
                'transfer_id': self.act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
            }),
            (f'batches/{self.batch.pk}/placements/', {
                'to_location_id': self.location.pk, 'quantity': '12.000',
                'op_at': '2026-09-10T13:00:00Z',
            }),
        ]:
            with self.subTest(path=path):
                response = self.client.post('/api/v1/' + path, body, format='json')
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.data['code'], 'PERMISSION_DENIED')

        self.login(self.tech)
        self.assertEqual(self.client.get('/api/v1/incoming-transfers/').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/storage-locations/').status_code, 403)
        self.tech.groups.add(Group.objects.get(name='Просмотр склада'))
        self.assertEqual(self.client.get('/api/v1/storage-locations/').status_code, 200)
        self.post(f'incoming-transfers/{self.act.pk}/receive/', {
            'received_at': '2026-09-10T11:00:00Z',
        }, 403)
        self.post(f'batches/{self.batch.pk}/admission-checks/', {
            'checked_at': '2026-09-10T12:00:00Z', 'decision': 'admitted',
        }, 403)

        self.store.employee.is_active = False
        self.store.employee.save(update_fields=['is_active'])
        self.login(self.store)
        self.get('storage-locations/')
        self.post(f'incoming-transfers/{self.act.pk}/receive/', {
            'received_at': '2026-09-10T11:00:00Z',
        }, 403)
        self.assertFalse(AuditLog.objects.exists())

    def test_list_filters_validation_and_not_found(self):
        self.get('incoming-transfers/', 400, received='maybe')
        self.get('incoming-transfers/', 400, item_id='x')
        self.get('storage-locations/', 400, status='busy')
        self.get('storage-locations/', 400, department_id='x')
        self.get('incoming-transfers/99999/', 404)
        self.get('storage-locations/99999/', 404)
        self.post('incoming-transfers/99999/receive/', {
            'received_at': '2026-09-10T11:00:00Z',
        }, 404)
        self.post('batches/99999/admission-checks/', {
            'checked_at': '2026-09-10T12:00:00Z', 'decision': 'admitted',
        }, 404)
        self.post('batches/99999/receipt/', {
            'transfer_id': self.act.pk, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
        }, 404)
        self.post('batches/99999/placements/', {
            'to_location_id': self.location.pk, 'quantity': '12.000',
            'op_at': '2026-09-10T13:00:00Z',
        }, 404)
        self.post(f'batches/{self.batch.pk}/receipt/', {
            'transfer_id': 99999, 'quantity': '12.000', 'op_at': '2026-09-10T12:30:00Z',
        }, 400)
        self.post(f'batches/{self.batch.pk}/placements/', {
            'to_location_id': 99999, 'quantity': '12.000', 'op_at': '2026-09-10T13:00:00Z',
        }, 400)

    def test_storage_groups_are_created_with_independent_read_and_write_rights(self):
        action = Group.objects.get(name='Приёмка и размещение')
        reader = Group.objects.get(name='Просмотр склада')
        self.assertTrue(reader.permissions.filter(codename='view_storagelocation').exists())
        self.assertFalse(reader.permissions.filter(codename='add_stockoperation').exists())
        self.assertTrue(action.permissions.filter(codename='add_stockoperation').exists())
        self.assertTrue(action.permissions.filter(codename='change_batchtransfer').exists())
