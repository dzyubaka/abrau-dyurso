from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from .models import Department, Employee
from .roles import ROLE_PERMISSIONS, create_roles


class BusinessRoleTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='worker')
        Employee.objects.create(
            user=self.user, personnel_no='001', full_name='Иван Иванов', position='Технолог',
            department=Department.objects.create(code='P1', name='Производство', dept_type='цех'),
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(self.user)}')

    @override_settings(DEBUG=True)
    def test_api_checks_assigned_group_on_each_request(self):
        url = reverse('batch-list')
        self.assertEqual(self.client.get(url).status_code, 403)
        self.user.groups.add(Group.objects.get(name='Механик'))
        self.assertEqual(self.client.get(url).status_code, 403)
        self.user.groups.add(Group.objects.get(name='Технолог'))
        self.assertEqual(self.client.get(url).status_code, 200)
        self.user.groups.clear()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_roles_only_grant_core_read_permissions(self):
        for name, codes in ROLE_PERMISSIONS.items():
            with self.subTest(role=name):
                group = Group.objects.get(name=name)
                self.assertCountEqual(
                    group.permissions.values_list('content_type__app_label', 'codename'),
                    [('core', code) for code in codes],
                )
                self.assertTrue(all(code.startswith('view_') for code in codes))

    def test_repeated_setup_preserves_existing_group_and_membership(self):
        group = Group.objects.get(name='Технолог')
        self.user.groups.add(group)
        group.permissions.clear()
        create_roles(using='default')
        self.assertEqual(self.user.groups.get(), group)
        self.assertFalse(group.permissions.exists())
