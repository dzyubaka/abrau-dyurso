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
from quality.models import ControlPoint, Indicator, IndicatorNorm, Measurement, Nonconformity, Sample, TestReport

from quality import releases
from quality.laboratory import add_result, sign_report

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
        cls.receiver = users.get(username='core_store')
        cls.receiver.groups.add(Group.objects.get(name='П1 · Получатель выжимки'))
        cls.grape_batch = Batch.objects.get(batch_no='CORE-GRAPE-01')
        cls.tank = Equipment.objects.get(inventory_no='CORE-T-01')
        cls.crusher = Equipment.objects.get(inventory_no='CORE-C-01')
        cls.press_equipment = Equipment.objects.get(inventory_no='CORE-P-01')
        cls.wine_tank = Equipment.objects.create(
            inventory_no='P1-T-02', name='Ёмкость виноматериала', equipment_type='tank',
            status='in_operation', department=cls.department,
        )
        cls.doc = NormativeDocument.objects.get(doc_number='CORE-DOC-01')
        cls.mash_item = Item.objects.create(
            code='P1-MASH', name='Виноградная мезга', item_type='intermediate', unit='кг',
        )
        cls.wine_item = Item.objects.create(
            code='P1-WINE', name='Виноматериал', item_type='product', unit='дал',
        )
        cls.pomace_item = Item.objects.create(
            code='P1-POMACE', name='Виноградная выжимка', item_type='byproduct', unit='кг',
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


    def finish_fermentation(self, card):
        card_id = card['processing_card']['id']
        crushed = self.crush(card)
        started = self.start_fermentation(card_id, crushed['mash_batch']['id'])
        self.login_as(self.operator_user)
        self.post(
            f'processing-cards/{card_id}/fermentation/measurements/',
            {
                'indicator_id': self.indicator.pk,
                'control_point_id': self.point.pk,
                'measured_at': timezone.now().isoformat(),
                'value_num': '1.5000',
            },
        )
        finished = self.post(
            f'processing-cards/{card_id}/fermentation/finish/',
            {'finished_at': timezone.now().isoformat()}, expected=200,
        )
        return card_id, crushed['mash_batch']['id'], finished

    def add_signed_report(self, batch, *, point=None, indicator=None, report_no=None):
        point = point or self.point
        indicator = indicator or self.indicator
        sample = Sample.objects.create(
            sample_no=report_no or f'P1-S-{Sample.objects.count() + 1}',
            batch=batch, control_point=point, sampled_at=timezone.now(),
            sampled_by=self.lab_user.employee,
        )
        report = TestReport.objects.create(
            report_no=report_no or f'P1-R-{TestReport.objects.count() + 1}',
            sample=sample, report_type='laboratory',
            tested_on=timezone.localdate(timezone=releases.MOSCOW), tester=self.lab_user.employee,
        )
        add_result(
            report_id=report.pk, indicator=indicator, value_num=Decimal('1.5000'),
            employee=self.lab_user.employee,
        )
        return sign_report(report_id=report.pk, employee=self.lab_user.employee)

    def authorize_pressing(self, card_id):
        self.login_as(self.technologist)
        return self.post(f'processing-cards/{card_id}/press-authorization/', {}, expected=200)

    def pressing_payload(self):
        return {
            'equipment_id': self.press_equipment.pk,
            'started_at': timezone.now().isoformat(),
            'finished_at': timezone.now().isoformat(),
            'wine_item_id': self.wine_item.pk,
            'wine_quantity': '80.000',
            'wine_equipment_id': self.wine_tank.pk,
            'pomace_item_id': self.pomace_item.pk,
            'pomace_quantity': '120.000',
        }

    def register_pressing(self, card_id):
        self.login_as(self.operator_user)
        return self.post(
            f'processing-cards/{card_id}/pressing/', self.pressing_payload(),
        )

    def test_press_authorization_requires_complete_measurements_and_signed_reports(self):
        card = self.create_card()
        card_id, mash_id, _ = self.finish_fermentation(card)

        context = self.get(f'processing-cards/{card_id}/pressing/context/')
        self.assertEqual(context['batch']['id'], mash_id)
        self.assertEqual(len(context['measurements']), 1)

        card_model = ProcessingCard.objects.get(pk=card_id)
        card_model.tech_card.press_criteria = ''
        card_model.tech_card.save(update_fields=['press_criteria'])
        self.login_as(self.technologist)
        response = self.client.post(
            f'/api/v1/processing-cards/{card_id}/press-authorization/', {},
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'PRESS_CRITERIA_REQUIRED')
        card_model.tech_card.press_criteria = 'По решению технолога'
        card_model.tech_card.save(update_fields=['press_criteria'])

        response = self.client.post(
            f'/api/v1/processing-cards/{card_id}/press-authorization/', {},
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'REPORT_REQUIRED')

        self.add_signed_report(Batch.objects.get(pk=mash_id))
        self.operator_user.groups.add(Group.objects.get(name='П1 · Технолог'))
        self.login_as(self.operator_user)
        response = self.client.post(
            f'/api/v1/processing-cards/{card_id}/press-authorization/', {},
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'TECHNOLOGIST_MISMATCH')
        self.operator_user.groups.remove(Group.objects.get(name='П1 · Технолог'))

        authorized = self.authorize_pressing(card_id)
        self.assertEqual(authorized['processing_card']['status'], 'press_allowed')
        self.assertEqual(authorized['processing_card']['press_allowed_by_id'], self.technologist.employee.pk)
        self.assertIsNotNone(authorized['processing_card']['press_allowed_at'])
        self.assertIn('test_report', authorized['test_reports'][0])
        self.assertIn('test_results', authorized['test_reports'][0])

    def test_press_authorization_blocks_missing_required_measurement(self):
        card = self.create_card()
        card_id, mash_id, _ = self.finish_fermentation(card)
        second_indicator = Indicator.objects.create(
            code='P1-ACIDITY', name='Кислотность', unit='г/л', indicator_type='physical',
        )
        IndicatorNorm.objects.create(
            item=self.mash_item, control_point=self.point, indicator=second_indicator,
            min_value=Decimal('1'), max_value=Decimal('2'),
        )
        self.add_signed_report(Batch.objects.get(pk=mash_id))
        self.login_as(self.technologist)
        response = self.client.post(
            f'/api/v1/processing-cards/{card_id}/press-authorization/', {},
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'MEASUREMENTS_INCOMPLETE')

    def test_pressing_requires_authorization_and_ready_equipment_then_creates_two_outputs(self):
        card = self.create_card()
        card_id, mash_id, _ = self.finish_fermentation(card)
        self.add_signed_report(Batch.objects.get(pk=mash_id))

        self.login_as(self.operator_user)
        response = self.client.post(
            f'/api/v1/processing-cards/{card_id}/pressing/', self.pressing_payload(),
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'INVALID_STATE')

        self.authorize_pressing(card_id)
        self.press_equipment.status = 'maintenance'
        self.press_equipment.save(update_fields=['status'])
        self.login_as(self.operator_user)
        response = self.client.post(
            f'/api/v1/processing-cards/{card_id}/pressing/', self.pressing_payload(),
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'EQUIPMENT_NOT_READY')
        self.press_equipment.status = 'in_operation'
        self.press_equipment.save(update_fields=['status'])
        self.wine_tank.status = 'maintenance'
        self.wine_tank.save(update_fields=['status'])
        response = self.client.post(
            f'/api/v1/processing-cards/{card_id}/pressing/', self.pressing_payload(),
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'EQUIPMENT_NOT_READY')
        self.wine_tank.status = 'in_operation'
        self.wine_tank.save(update_fields=['status'])

        result = self.register_pressing(card_id)
        self.assertEqual(result['processing_card']['status'], 'pressed')
        self.assertEqual(result['wine_batch']['status'], 'produced')
        self.assertEqual(result['pomace_batch']['status'], 'produced')
        self.assertEqual(len(result['batch_links']), 2)
        pressing_detail = self.get(f'processing-cards/{card_id}/pressing/')
        self.assertEqual(pressing_detail['pomace_batch']['id'], result['pomace_batch']['id'])
        mash = Batch.objects.get(pk=mash_id)
        self.assertEqual(mash.status, 'processed')
        self.assertEqual(
            Batch.objects.get(pk=result['pomace_batch']['id']).incoming_links.get().source_batch_id,
            mash_id,
        )

    def test_pomace_transfer_requires_positive_quality_and_recipient_confirmation(self):
        card = self.create_card()
        card_id, mash_id, _ = self.finish_fermentation(card)
        self.add_signed_report(Batch.objects.get(pk=mash_id))
        self.authorize_pressing(card_id)
        pressed = self.register_pressing(card_id)
        pomace = pressed['pomace_batch']
        transfer_path = f'processing-cards/{card_id}/pomace-transfers/'

        self.login_as(self.operator_user)
        quality = self.get(f'processing-cards/{card_id}/pomace-quality/')
        self.assertFalse(quality['ready'])
        self.assertIn('NORM_REQUIRED', quality['reasons'])
        response = self.client.post('/api/v1/' + transfer_path, {
            'batch_id': pomace['id'], 'quantity': pomace['quantity'],
            'from_department_id': self.department.pk,
            'to_department_id': self.receiver.employee.department_id,
            'transferred_at': timezone.now().isoformat(),
        }, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'POMACE_QUALITY_FAILED')

        pomace_point = ControlPoint.objects.create(code='P1-POMACE', name='Контроль выжимки', process_code='1.3')
        IndicatorNorm.objects.create(
            item=self.pomace_item, control_point=pomace_point, indicator=self.indicator,
            min_value=Decimal('1'), max_value=Decimal('2'),
        )
        self.add_signed_report(Batch.objects.get(pk=pomace['id']), point=pomace_point)
        quality = self.get(f'processing-cards/{card_id}/pomace-quality/')
        self.assertTrue(quality['ready'])
        self.assertIn('test_report', quality['test_reports'][0])
        self.assertIn('test_results', quality['test_reports'][0])
        response = self.client.post('/api/v1/' + transfer_path, {
            'batch_id': pomace['id'], 'quantity': '1.000',
            'from_department_id': self.department.pk,
            'to_department_id': self.receiver.employee.department_id,
            'transferred_at': timezone.now().isoformat(),
        }, format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'TRANSFER_QUANTITY_MISMATCH')

        key = uuid4()
        payload = {
            'batch_id': pomace['id'], 'quantity': pomace['quantity'],
            'from_department_id': self.department.pk,
            'to_department_id': self.receiver.employee.department_id,
            'transferred_at': timezone.now().isoformat(),
        }
        created = self.post(transfer_path, payload, key=key)
        self.assertEqual(created['processing_card']['status'], 'transfer_pending')
        self.assertEqual(created, self.post(transfer_path, payload, key=key))
        self.assertEqual(len(self.get(transfer_path)), 1)

        self.login_as(self.receiver)
        self.assertEqual(self.get('pomace-transfers/')[0]['card_id'], card_id)
        detail = self.get(
            f'processing-cards/{card_id}/pomace-transfers/{created["batch_transfer"]["id"]}/',
        )
        self.assertEqual(detail['batch']['id'], pomace['id'])
        self.assertEqual(detail['processing_card']['id'], card_id)
        self.assertEqual([batch['id'] for batch in self.get('batches/')], [pomace['id']])
        self.assertEqual(
            [transfer['id'] for transfer in self.get('batch-transfers/')],
            [created['batch_transfer']['id']],
        )
        self.get(f'batches/{mash_id}/', expected=404)
        self.get(f'batches/{pressed["wine_batch"]["id"]}/', expected=404)
        received = self.post(
            f'processing-cards/{card_id}/pomace-transfers/{created["batch_transfer"]["id"]}/confirm/',
            {'received_at': timezone.now().isoformat()},
            expected=200,
        )
        self.assertEqual(received['processing_card']['status'], 'transferred')
        self.assertEqual(received['batch']['status'], 'transferred')
        self.assertEqual(received['batch_transfer']['received_by_id'], self.receiver.employee.pk)
        self.assertIsNotNone(received['batch_transfer']['received_at'])

    def test_pomace_transfer_cannot_be_confirmed_by_another_department(self):
        card = self.create_card()
        card_id, mash_id, _ = self.finish_fermentation(card)
        self.add_signed_report(Batch.objects.get(pk=mash_id))
        self.authorize_pressing(card_id)
        pressed = self.register_pressing(card_id)
        pomace = Batch.objects.get(pk=pressed['pomace_batch']['id'])
        pomace_point = ControlPoint.objects.create(code='P1-POMACE-2', name='Контроль выжимки 2', process_code='1.3')
        IndicatorNorm.objects.create(
            item=self.pomace_item, control_point=pomace_point, indicator=self.indicator,
            min_value=Decimal('1'), max_value=Decimal('2'),
        )
        self.add_signed_report(pomace, point=pomace_point)
        created = self.post(
            f'processing-cards/{card_id}/pomace-transfers/',
            {
                'batch_id': pomace.pk, 'quantity': pomace.quantity,
                'from_department_id': self.department.pk,
                'to_department_id': self.receiver.employee.department_id,
                'transferred_at': timezone.now().isoformat(),
            },
        )

        self.login_as(self.operator_user)
        self.operator_user.groups.add(Group.objects.get(name='П1 · Получатель выжимки'))
        response = self.client.post(
            f'/api/v1/processing-cards/{card_id}/pomace-transfers/{created["batch_transfer"]["id"]}/confirm/',
            {'received_at': timezone.now().isoformat()},
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'RECIPIENT_MISMATCH')


    def test_press_authorization_blocks_open_nonconformity(self):
        card = self.create_card()
        card_id, mash_id, _ = self.finish_fermentation(card)
        mash = Batch.objects.get(pk=mash_id)
        self.add_signed_report(mash)
        releases.register_case(
            batch_id=mash_id, employee=self.lab_user.employee,
            source='production', description='Открытое несоответствие для проверки допуска.',
        )
        self.login_as(self.technologist)
        response = self.client.post(
            f'/api/v1/processing-cards/{card_id}/press-authorization/', {},
            format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'NONCONFORMITY_OPEN')


    def test_p1_02_routes_reject_user_without_specific_permissions(self):
        visitor = get_user_model().objects.create_user(username='p1_02_visitor')
        self.login_as(visitor)
        for path in (
            'pressing/context/', 'pressing/', 'pomace-quality/', 'pomace-transfers/',
        ):
            response = self.client.get(f'/api/v1/processing-cards/1/{path}')
            self.assertEqual(response.status_code, 403, response.data)

        for path in (
            'press-authorization/', 'pressing/', 'pomace-transfers/',
        ):
            response = self.client.post(
                f'/api/v1/processing-cards/1/{path}', {},
                format='json', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
            )
            self.assertEqual(response.status_code, 403, response.data)

        response = self.client.get('/api/v1/pomace-transfers/')
        self.assertEqual(response.status_code, 403, response.data)
