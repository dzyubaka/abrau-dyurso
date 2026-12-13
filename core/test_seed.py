from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from .models import (
    Batch, BatchLink, BatchTransfer, Department, Employee, Equipment, Item, NormativeDocument,
)

User = get_user_model()


class SeedCoreTests(TestCase):
    def test_seed_creates_linked_data_and_preserves_local_changes(self):
        call_command('seed_core', stdout=StringIO())
        user = User.objects.get(username='core_technologist')
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.has_perm('core.view_batch'))
        self.assertFalse(user.is_staff)
        act = BatchTransfer.objects.get(act_no='CORE-ACT-01')
        self.assertEqual(act.transferred_by, user.employee)
        self.assertEqual(act.received_by.department, act.to_department)
        self.assertEqual(act.batch.batch_no, 'CORE-OIL-01')
        self.assertEqual(act.batch.incoming_links.get().source_batch.batch_no, 'CORE-SEED-01')

        user.groups.clear()
        Batch.objects.filter(batch_no='CORE-GRAPE-01').update(status='consumed')
        call_command('seed_core', stdout=StringIO())
        self.assertFalse(user.groups.exists())
        self.assertEqual(User.objects.get(pk=user.pk).password, user.password)
        self.assertEqual(Batch.objects.get(batch_no='CORE-GRAPE-01').status, 'consumed')
        for model, count in [
            (User, 5), (Employee, 5), (Department, 5), (Item, 3), (Equipment, 3),
            (NormativeDocument, 1), (Batch, 3), (BatchLink, 1), (BatchTransfer, 1),
        ]:
            with self.subTest(model=model):
                self.assertEqual(model.objects.count(), count)

    def test_login_collision_rolls_back_without_granting_rights(self):
        user = User.objects.create_user(username='core_store')
        with self.assertRaisesMessage(CommandError, 'Логин core_store занят'):
            call_command('seed_core')
        self.assertFalse(user.groups.exists())
        self.assertFalse(Employee.objects.exists())
        self.assertFalse(User.objects.filter(username='core_technologist').exists())
        self.assertFalse(Department.objects.exists())

    def test_customized_group_is_not_assigned(self):
        group = Group.objects.get(name='Кладовщик')
        group.permissions.add(Permission.objects.get(content_type__app_label='auth', codename='add_user'))
        with self.assertRaisesMessage(CommandError, 'Права группы'):
            call_command('seed_core')
        self.assertFalse(User.objects.exists())
