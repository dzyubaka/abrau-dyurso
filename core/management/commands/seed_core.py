from datetime import UTC, datetime

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import (
    Batch, BatchLink, BatchTransfer, Department, Employee, Equipment, Item, NormativeDocument,
)
from core.roles import ROLE_PERMISSIONS


def seed_employee(department, username, full_name, role):
    personnel_no = department.code + '-01'
    user, created = get_user_model().objects.get_or_create(
        username=username, defaults={'password': make_password(None)},
    )
    if not created:
        employee = Employee.objects.filter(personnel_no=personnel_no, user=user).first()
        if employee is None:
            raise CommandError(f'Логин {username} занят. Загрузка отменена.')
        return employee

    if Employee.objects.filter(personnel_no=personnel_no).exists():
        raise CommandError(f'Табельный номер {personnel_no} занят. Загрузка отменена.')
    try:
        group = Group.objects.get(name=role)
    except Group.DoesNotExist as exc:
        raise CommandError(f'Нет группы «{role}». Выполните python manage.py migrate.') from exc
    permissions = set(group.permissions.values_list('content_type__app_label', 'codename'))
    if permissions != {('core', code) for code in ROLE_PERMISSIONS[role]}:
        raise CommandError(f'Права группы «{role}» отличаются от стартовых. Загрузка отменена.')
    user.groups.add(group)
    return Employee.objects.create(
        personnel_no=personnel_no, user=user, full_name=full_name, position=role,
        department=department,
    )


class Command(BaseCommand):
    help = 'Загрузить тестовые справочники, сотрудников и партии для локальной разработки.'

    @transaction.atomic
    def handle(self, *args, **options):
        departments = {}
        for code, name, dept_type in [
            ('PROD', 'Переработка', 'workshop'),
            ('MECH', 'Служба главного механика', 'service'),
            ('QC', 'Отдел технического контроля', 'department'),
            ('STORE', 'Склад косточек и масла', 'warehouse'),
            ('DEV', 'Развитие продукта', 'department'),
        ]:
            departments[code], _ = Department.objects.get_or_create(
                code=f'CORE-{code}', defaults={'name': name, 'dept_type': dept_type},
            )

        production = departments['PROD']
        warehouse = departments['STORE']
        sender = seed_employee(production, 'core_technologist', 'Анна Лозова', 'Технолог')
        receiver = seed_employee(warehouse, 'core_store', 'Ян Орлов', 'Кладовщик')
        seed_employee(departments['MECH'], 'core_mechanic', 'Павел Соснов', 'Механик')
        seed_employee(departments['QC'], 'core_quality', 'Лидия Полева', 'ОТК')
        seed_employee(departments['DEV'], 'core_product', 'Илья Озеров', 'Менеджер по развитию продукта')

        for inventory_no, name, kind in [
            ('CORE-T-01', 'Ёмкость брожения', 'tank'),
            ('CORE-C-01', 'Дробилка винограда', 'crusher'),
            ('CORE-P-01', 'Пресс', 'press'),
        ]:
            Equipment.objects.get_or_create(
                inventory_no=inventory_no,
                defaults={
                    'name': name, 'equipment_type': kind, 'status': 'in_operation',
                    'department': production,
                },
            )
        NormativeDocument.objects.get_or_create(
            doc_number='CORE-DOC-01', version='1',
            defaults={
                'doc_type': 'instruction', 'title': 'Учебная инструкция по хранению масла',
                'status': 'active',
            },
        )

        batches = {}
        for code, name, kind, unit, quantity, hour, department, status in [
            ('GRAPE', 'Виноград', 'raw_material', 'кг', 1000, 7, production, 'accepted'),
            ('SEED', 'Подготовленные косточки', 'intermediate', 'кг', 100, 8, production, 'consumed'),
            ('OIL', 'Масло виноградных косточек', 'product', 'л', 12, 9, warehouse, 'transferred'),
        ]:
            item, _ = Item.objects.get_or_create(
                code=f'CORE-{code}', defaults={'name': name, 'item_type': kind, 'unit': unit},
            )
            batches[code], _ = Batch.objects.get_or_create(
                batch_no=f'CORE-{code}-01',
                defaults={
                    'item': item, 'quantity': quantity, 'harvest_year': 2026,
                    'created_at': datetime(2026, 9, 10, hour, tzinfo=UTC),
                    'department': department, 'status': status,
                },
            )

        BatchLink.objects.get_or_create(
            source_batch=batches['SEED'], result_batch=batches['OIL'], operation=None,
            defaults={'quantity': 100},
        )
        BatchTransfer.objects.get_or_create(
            act_no='CORE-ACT-01',
            defaults={
                'batch': batches['OIL'], 'quantity': 12,
                'from_department': production, 'to_department': warehouse,
                'transferred_by': sender, 'transferred_at': datetime(2026, 9, 10, 10, tzinfo=UTC),
                'received_by': receiver, 'received_at': datetime(2026, 9, 10, 11, tzinfo=UTC),
            },
        )
        self.stdout.write(self.style.SUCCESS('Стартовые данные для разработки загружены.'))
