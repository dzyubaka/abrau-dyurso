from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from core.models import Batch, Department, Employee, Equipment, Item, NormativeDocument
from quality.models import ControlPoint, Indicator, IndicatorNorm, Measurement, Nonconformity

from .models import MaterialUsage, ProcessOperation, ProcessingCard, TechCard, TechCardMaterial


@override_settings(DEBUG=True)
class ProductionApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_core')
        users = get_user_model().objects
        cls.technologist = users.get(username='core_technologist')
        cls.technologist.groups.add(Group.objects.get(name='П1 · Технолог'))
        cls.lab_user = users.get(username='core_quality')
        cls.lab_user.groups.add(Group.objects.get(name='П1 · Лаборант'))
        cls.department = Department.objects.get(code='CORE-PROD')
        cls.operator_user = users.create_user(username='p1_operator', password='test-password')
        cls.operator = Employee.objects.create(
            personnel_no='P1-OP-01', full_name='Оператор П1', position='Оператор',
            department=cls.department, user=cls.operator_user,
        )
        cls.operator_user.groups.add(Group.objects.get(name='П1 · Оператор'))
        cls.grape_batch = Batch.objects.get(batch_no='CORE-GRAPE-01')
        cls.tank = Equipment.objects.get(inventory_no='CORE-T-01')
        cls.crusher = Equipment.objects.get(inventory_no='CORE-C-01')
        cls.doc = NormativeDocument.objects.get(doc_number='CORE-DOC-01')
        cls.mash_item = Item.objects.create(
            code='P1-MASH', name='Виноградная мезга', item_type='intermediate', unit='кг',
        )
        cls.material_item = Item.objects.create(
            code='P1-ADDITIVE', name='Технологическая добавка', item_type='raw_material', unit='кг',
        )
        cls.material_batch = Batch.objects.create(
            batch_no='P1-ADDITIVE-01', item=cls.material_item, quantity=Decimal('10'),
            created_at=timezone.now() - timedelta(days=1), department=cls.department, status='accepted',
        )
        cls.tech_card = TechCard.objects.create(
            doc=cls.doc, route='Красное вино: брожение на мезге', item=cls.grape_batch.item,
            destemming=True, ferm_temp_min=Decimal('20'), ferm_temp_max=Decimal('28'),
            ferm_days_plan=7, press_criteria='По решению технолога',
        )
        TechCardMaterial.objects.create(
            tech_card=cls.tech_card, item=cls.material_item, rate=Decimal('2'), stage='start',
        )
        cls.point = ControlPoint.objects.create(
            code='P1-FERM', name='Брожение', process_code='1.3',
        )
        cls.indicator = Indicator.objects.create(
            code='P1-DENSITY', name='Плотность', unit='усл. ед.', indicator_type='physical',
        )
        IndicatorNorm.objects.create(
            item=cls.mash_item, control_point=cls.point, indicator=cls.indicator,
            min_value=Decimal('1'), max_value=Decimal('2'),
        )

    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')

    def post(self, path, data, expected=201, key=None):
        response = self.client.post(
            '/api/v1/' + path, data, format='json', HTTP_IDEMPOTENCY_KEY=str(key or uuid4()),
        )
        self.assertEqual(response.status_code, expected, response.data)
        return response.json()

    def get(self, path, expected=200, **params):
        response = self.client.get('/api/v1/' + path, params)
        self.assertEqual(response.status_code, expected, response.data)
        return response.json()

    def create_card(self):
        self.login_as(self.technologist)
        return self.post('processing-cards/', {
            'grape_batch_id': self.grape_batch.pk,
            'tech_card_id': self.tech_card.pk,
            'tank_id': self.tank.pk,
            'operator_id': self.operator.pk,
        })

    def crush(self, card):
        self.login_as(self.operator_user)
        started_at = card['processing_card']['created_at']
        return self.post(f"processing-cards/{card['processing_card']['id']}/crushing/", {
            'equipment_id': self.crusher.pk,
            'started_at': started_at,
            'finished_at': timezone.now().isoformat(),
            'mash_item_id': self.mash_item.pk,
            'mash_quantity': '995.000',
        })

    def start_fermentation(self, card_id, mash_batch_id, *, materials=None, key=None):
        self.login_as(self.operator_user)
        return self.post(f'processing-cards/{card_id}/fermentation/', {
            'mash_batch_id': mash_batch_id,
            'started_at': timezone.now().isoformat(),
            'materials': materials or [],
        }, key=key)

    def test_create_processing_card_and_prevent_second_card_for_same_batch(self):
        card = self.create_card()
        self.assertEqual(card['processing_card']['status'], 'prepared')
        self.assertEqual(card['processing_card']['technologist_id'], self.technologist.employee.pk)
        self.assertEqual(card['processing_card']['operator_id'], self.operator.pk)
        self.assertEqual(self.get('processing-cards/', grape_batch_id=self.grape_batch.pk), [card['processing_card']])

        self.login_as(self.technologist)
        response = self.client.post('/api/v1/processing-cards/', {
            'grape_batch_id': self.grape_batch.pk, 'tech_card_id': self.tech_card.pk,
            'tank_id': self.tank.pk, 'operator_id': self.operator.pk,
        }, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'DUPLICATE_KEY')

    def test_crushing_creates_mash_traceability_and_blocks_unready_tank(self):
        card = self.create_card()
        self.tank.status = 'maintenance'
        self.tank.save(update_fields=('status',))
        self.login_as(self.operator_user)
        response = self.client.post(f"/api/v1/processing-cards/{card['processing_card']['id']}/crushing/", {
            'equipment_id': self.crusher.pk, 'started_at': card['processing_card']['created_at'],
            'finished_at': timezone.now().isoformat(), 'mash_item_id': self.mash_item.pk,
            'mash_quantity': '995',
        }, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'EQUIPMENT_NOT_READY')
        self.tank.status = 'in_operation'
        self.tank.save(update_fields=('status',))

        result = self.crush(card)
        self.assertEqual(result['processing_card']['status'], 'crushed')
        self.assertEqual(result['mash_batch']['status'], 'mash')
        link = self.grape_batch.outgoing_links.get(result_batch_id=result['mash_batch']['id'])
        self.assertEqual(link.operation_id, result['process_operation']['id'])
        self.assertEqual(link.quantity, self.grape_batch.quantity)

    def test_start_fermentation_records_materials_and_is_idempotent(self):
        card = self.create_card()
        crushed = self.crush(card)
        key = uuid4()
        payload = {
            'mash_batch_id': crushed['mash_batch']['id'],
            'started_at': timezone.now().isoformat(),
            'materials': [{
                'item_id': self.material_item.pk,
                'material_batch_id': self.material_batch.pk,
                'quantity': '1.500',
            }],
        }
        self.login_as(self.operator_user)
        first = self.post(f"processing-cards/{card['processing_card']['id']}/fermentation/", payload, key=key)
        second = self.post(f"processing-cards/{card['processing_card']['id']}/fermentation/", payload, key=key)
        self.assertEqual(first, second)
        conflict = self.client.post(
            f"/api/v1/processing-cards/{card['processing_card']['id']}/fermentation/",
            {**payload, 'started_at': (timezone.now() + timedelta(seconds=1)).isoformat()},
            format='json', HTTP_IDEMPOTENCY_KEY=str(key),
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.data['code'], 'IDEMPOTENCY_CONFLICT')
        self.assertEqual(len(first['material_usage']), 1)
        self.assertEqual(first['batch']['status'], 'fermenting')
        self.assertEqual(MaterialUsage.objects.filter(operation_id=first['process_operation']['id']).count(), 1)

    def test_additional_material_usage_counts_against_cumulative_tech_card_rate(self):
        card = self.create_card()
        crushed = self.crush(card)
        started = self.start_fermentation(
            card['processing_card']['id'], crushed['mash_batch']['id'],
            materials=[{
                'item_id': self.material_item.pk,
                'material_batch_id': self.material_batch.pk,
                'quantity': '1.500',
            }],
        )
        self.login_as(self.operator_user)
        path = f"processing-cards/{card['processing_card']['id']}/fermentation/materials/"
        added = self.post(path, {
            'item_id': self.material_item.pk,
            'material_batch_id': self.material_batch.pk,
            'quantity': '0.500',
        })
        self.assertEqual(added['operation_id'], started['process_operation']['id'])
        response = self.client.post(
            '/api/v1/' + path, {
                'item_id': self.material_item.pk,
                'material_batch_id': self.material_batch.pk,
                'quantity': '0.100',
            }, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(MaterialUsage.objects.filter(operation_id=started['process_operation']['id']).count(), 2)

    def test_material_usage_cannot_exceed_tech_card_rate_or_batch_balance(self):
        card = self.create_card()
        crushed = self.crush(card)
        self.login_as(self.operator_user)
        payload = {
            'mash_batch_id': crushed['mash_batch']['id'], 'started_at': timezone.now().isoformat(),
            'materials': [{
                'item_id': self.material_item.pk, 'material_batch_id': self.material_batch.pk,
                'quantity': '3.000',
            }],
        }
        response = self.client.post(
            f"/api/v1/processing-cards/{card['processing_card']['id']}/fermentation/",
            payload, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('materials', response.data['details'][0]['field'])

    def test_material_usage_cannot_exceed_available_batch_balance(self):
        card = self.create_card()
        crushed = self.crush(card)
        small_batch = Batch.objects.create(
            batch_no='P1-ADDITIVE-SMALL', item=self.material_item, quantity=Decimal('1'),
            created_at=timezone.now() - timedelta(days=1), department=self.department, status='accepted',
        )
        self.login_as(self.operator_user)
        response = self.client.post(
            f"/api/v1/processing-cards/{card['processing_card']['id']}/fermentation/",
            {
                'mash_batch_id': crushed['mash_batch']['id'],
                'started_at': timezone.now().isoformat(),
                'materials': [{
                    'item_id': self.material_item.pk,
                    'material_batch_id': small_batch.pk,
                    'quantity': '1.500',
                }],
            }, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'INSUFFICIENT_MATERIAL')

    def test_crushing_rolls_back_when_audit_fails(self):
        card = self.create_card()
        self.login_as(self.operator_user)
        with patch('production.operations._audit', side_effect=RuntimeError('audit failed')):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    f"/api/v1/processing-cards/{card['processing_card']['id']}/crushing/",
                    {
                        'equipment_id': self.crusher.pk,
                        'started_at': card['processing_card']['created_at'],
                        'finished_at': timezone.now().isoformat(),
                        'mash_item_id': self.mash_item.pk,
                        'mash_quantity': '995.000',
                    }, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
                )
        self.assertFalse(ProcessOperation.objects.filter(card_id=card['processing_card']['id']).exists())
        self.assertFalse(Batch.objects.filter(item=self.mash_item).exists())
        self.assertEqual(ProcessingCard.objects.get(pk=card['processing_card']['id']).status, 'prepared')

    def test_measurement_uses_fermentation_norm_and_creates_quality_signal(self):
        card = self.create_card()
        crushed = self.crush(card)
        started = self.start_fermentation(card['processing_card']['id'], crushed['mash_batch']['id'])
        self.login_as(self.operator_user)
        result = self.post(
            f"processing-cards/{card['processing_card']['id']}/fermentation/measurements/",
            {
                'indicator_id': self.indicator.pk, 'control_point_id': self.point.pk,
                'measured_at': started['process_operation']['started_at'], 'value_num': '2.5000',
            },
        )
        self.assertFalse(result['measurement']['is_compliant'])
        self.assertEqual(len(result['nonconformities']), 1)
        self.assertEqual(result['nonconformities'][0]['source'], 'production')
        self.assertEqual(Nonconformity.objects.filter(measurement_id=result['measurement']['id']).count(), 1)
        journal = self.get(f"processing-cards/{card['processing_card']['id']}/fermentation/journal/")
        self.assertEqual(len(journal['measurements']), 1)
        self.assertEqual(len(journal['nonconformities']), 1)
        self.assertEqual(len(self.get(
            f"processing-cards/{card['processing_card']['id']}/fermentation/nonconformities/"
        )), 1)

    def test_p1_lab_user_can_record_measurement_without_being_assigned_operator(self):
        card = self.create_card()
        crushed = self.crush(card)
        started = self.start_fermentation(card['processing_card']['id'], crushed['mash_batch']['id'])
        self.login_as(self.lab_user)
        result = self.post(
            f"processing-cards/{card['processing_card']['id']}/fermentation/measurements/",
            {
                'indicator_id': self.indicator.pk, 'control_point_id': self.point.pk,
                'measured_at': started['process_operation']['started_at'], 'value_num': '1.5000',
            },
        )
        self.assertEqual(result['measurement']['measured_by_id'], self.lab_user.employee.pk)
        self.assertTrue(result['measurement']['is_compliant'])

    def test_fermentation_cannot_finish_without_measurement_then_finishes(self):
        card = self.create_card()
        crushed = self.crush(card)
        started = self.start_fermentation(card['processing_card']['id'], crushed['mash_batch']['id'])
        self.login_as(self.operator_user)
        path = f"/api/v1/processing-cards/{card['processing_card']['id']}/fermentation/finish/"
        response = self.client.post(
            path, {'finished_at': timezone.now().isoformat()},
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'MEASUREMENT_REQUIRED')

        self.post(
            f"processing-cards/{card['processing_card']['id']}/fermentation/measurements/",
            {
                'indicator_id': self.indicator.pk, 'control_point_id': self.point.pk,
                'measured_at': started['process_operation']['started_at'], 'value_num': '1.5000',
            },
        )
        result = self.post(
            f"processing-cards/{card['processing_card']['id']}/fermentation/finish/",
            {'finished_at': timezone.now().isoformat()}, expected=200,
        )
        self.assertEqual(result['processing_card']['status'], 'fermented')
        self.assertEqual(result['batch']['status'], 'fermented')
        self.assertIsNotNone(result['process_operation']['finished_at'])

    def test_post_requires_idempotency_key(self):
        self.login_as(self.technologist)
        response = self.client.post('/api/v1/processing-cards/', {
            'grape_batch_id': self.grape_batch.pk, 'tech_card_id': self.tech_card.pk,
            'tank_id': self.tank.pk, 'operator_id': self.operator.pk,
        }, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['code'], 'VALIDATION_ERROR')

    def test_business_routes_reject_user_without_p1_permission_in_debug(self):
        reader = get_user_model().objects.get(username='core_store')
        self.login_as(reader)
        response = self.client.get('/api/v1/tech-cards/')
        self.assertEqual(response.status_code, 403)

        response = self.client.post('/api/v1/processing-cards/', {}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_control_plan_and_equipment_readiness_are_available(self):
        card = self.create_card()
        crushed = self.crush(card)
        plan = self.get(f"processing-cards/{card['processing_card']['id']}/fermentation/control-plan/")
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]['indicator']['id'], self.indicator.pk)
        readiness = self.get(f'equipment/{self.tank.pk}/readiness/')
        self.assertTrue(readiness['ready'])
        context = self.get(f"processing-cards/{card['processing_card']['id']}/fermentation/context/")
        self.assertEqual(context['mash_batch']['id'], crushed['mash_batch']['id'])
