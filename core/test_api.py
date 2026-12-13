from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from . import models


class CoreAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username='reader')
        cls.department = models.Department.objects.create(code='P', name='Производство', dept_type='shop')
        cls.storage = models.Department.objects.create(code='S', name='Склад', dept_type='warehouse')
        cls.employee = models.Employee.objects.create(
            personnel_no='001', full_name='Иван Тестов', position='Технолог',
            department=cls.department, user=cls.user,
        )
        item = models.Item.objects.create(code='SEED', name='Косточки', item_type='material', unit='кг')
        oil = models.Item.objects.create(code='OIL', name='Масло', item_type='product', unit='л')
        cls.equipment = models.Equipment.objects.create(
            inventory_no='P01', name='Пресс', equipment_type='press', department=cls.department,
            status='active',
        )
        cls.doc = models.NormativeDocument.objects.create(
            doc_type='method', title='Методика', approved_by=cls.employee, status='active',
        )
        now = timezone.now()
        cls.source = models.Batch.objects.create(
            batch_no='SEED-01', item=item, quantity='100.000', created_at=now, status='accepted',
        )
        cls.result = models.Batch.objects.create(
            batch_no='OIL-01', item=oil, quantity='12.000', created_at=now, status='transfer_pending',
        )
        models.BatchLink.objects.create(source_batch=cls.source, result_batch=cls.result, quantity='100')
        cls.transfer = models.BatchTransfer.objects.create(
            act_no='A-01', batch=cls.result, quantity='12.000', from_department=cls.department,
            to_department=cls.storage, transferred_by=cls.employee, transferred_at=now,
        )

    def authenticate(self):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(self.user)}')

    def grant(self, codename):
        self.user.user_permissions.add(Permission.objects.get(
            content_type__app_label='core', codename=codename,
        ))

    @override_settings(DEBUG=True)
    def test_read_permissions_even_in_debug(self):
        routes = (
            ('departments/', 'view_department', 'id', self.department.id),
            ('employees/', 'view_employee', 'department_id', self.department.id),
            ('items/', 'view_item', 'code', 'OIL'),
            ('equipment/', 'view_equipment', 'inventory_no', self.equipment.inventory_no),
            ('normative-docs/', 'view_normativedocument', 'approved_by_id', self.employee.id),
            ('batches/', 'view_batch', 'batch_no', self.result.batch_no),
            (f'batches/{self.source.id}/', 'view_batch', 'id', self.source.id),
            ('batch-transfers/', 'view_batchtransfer', 'act_no', self.transfer.act_no),
        )
        for path, permission, field, expected in routes:
            with self.subTest(path=path):
                url = f'/api/v1/{path}'
                self.user.user_permissions.clear()
                self.client.credentials()
                self.assertEqual(self.client.get(url).status_code, 401)
                self.authenticate()
                self.assertEqual(self.client.get(url).status_code, 403)
                self.grant(permission)
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                data = response.json()
                row = data[0] if isinstance(data, list) else data
                self.assertEqual(row[field], expected)
                self.assertNotIn('user_id', row)
                self.assertEqual(self.client.head(url).status_code, 200)
                self.assertEqual(self.client.post(url, {}).status_code, 403)

    def test_search_and_follow_batch_links_in_both_directions(self):
        self.authenticate()
        self.grant('view_batch')
        url = '/api/v1/batches/'
        rows = self.client.get(url, {'batch_no': 'OIL-01'}).json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['quantity'], '12.000')
        self.assertEqual(rows[0]['incoming_links'], [{'id': self.source.id, 'batch_no': 'SEED-01'}])
        self.assertEqual(rows[0]['outgoing_links'], [])
        source = self.client.get(f'{url}{self.source.id}/').json()
        self.assertEqual(source['outgoing_links'], [{'id': self.result.id, 'batch_no': 'OIL-01'}])
        self.assertEqual(self.client.get(url, {'status': 'accepted'}).json(), [source])
        self.assertEqual(self.client.get(url, {'batch_no': 'OIL'}).json(), [])
        self.assertEqual(self.client.get(url, {'batch_no': 'OIL-01', 'status': 'accepted'}).json(), [])
        self.assertEqual(self.client.get(f'{url}0/').status_code, 404)

    def test_transfer_refers_to_batch_and_both_departments(self):
        self.authenticate()
        self.grant('view_batchtransfer')
        transfer, = self.client.get('/api/v1/batch-transfers/').json()
        self.assertEqual(transfer['batch_id'], self.result.id)
        self.assertEqual(transfer['from_department_id'], self.department.id)
        self.assertEqual(transfer['to_department_id'], self.storage.id)
        self.assertEqual(transfer['transferred_by_id'], self.employee.id)
        self.assertIsNone(transfer['received_by_id'])

    def test_superuser_can_show_all_read_routes_without_groups(self):
        admin = get_user_model().objects.create_superuser(username='demo_admin')
        self.client.force_login(admin)
        self.assertEqual(self.client.get('/admin/').status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(admin)}')
        for path in (
            'departments/', 'employees/', 'items/', 'equipment/', 'normative-docs/',
            'batches/', f'batches/{self.source.id}/', 'batch-transfers/',
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(f'/api/v1/{path}').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/batches/', {}).status_code, 403)
