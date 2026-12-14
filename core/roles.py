from django.apps import apps as django_apps
from django.db import transaction


ROLE_PERMISSIONS = {
    'Технолог': (
        'view_department', 'view_employee', 'view_item', 'view_equipment',
        'view_normativedocument', 'view_batch', 'view_batchtransfer',
    ),
    'Оператор': ('view_department', 'view_item', 'view_equipment', 'view_batch', 'view_batchtransfer'),
    'Получатель выжимки': ('view_department', 'view_item', 'view_batch', 'view_batchtransfer'),
    'Механик': ('view_equipment', 'view_normativedocument'),
    'Главный механик': ('view_department', 'view_employee', 'view_equipment', 'view_normativedocument'),
    'Лаборант': ('view_item', 'view_equipment', 'view_normativedocument', 'view_batch'),
    'ОТК': ('view_item', 'view_normativedocument', 'view_batch', 'view_batchtransfer'),
    'Санитарный контроль': ('view_department', 'view_equipment', 'view_normativedocument'),
    'Менеджер по развитию продукта': (
        'view_department', 'view_employee', 'view_item', 'view_equipment', 'view_normativedocument',
    ),
    'Продуктовый комитет': ('view_item', 'view_normativedocument'),
    'Кладовщик': ('view_department', 'view_item', 'view_equipment', 'view_batch', 'view_batchtransfer'),
}


def create_roles(using, apps=django_apps, *, app_label='core', roles=ROLE_PERMISSIONS, **kwargs):
    """Создаём группы после стандартных прав Django, сохраняя ручные назначения."""
    try:
        Group = apps.get_model('auth', 'Group')
        Permission = apps.get_model('auth', 'Permission')
    except LookupError:
        return

    required = {code for codes in roles.values() for code in codes}
    permissions = {
        permission.codename: permission
        for permission in Permission.objects.using(using).filter(
            content_type__app_label=app_label, codename__in=required,
        )
    }
    if required != permissions.keys():
        # При частичной миграции доступны ещё не все модели.
        return

    with transaction.atomic(using=using):
        for name, codes in roles.items():
            group, created = Group.objects.using(using).get_or_create(name=name)
            if created:
                group.permissions.add(*(permissions[code] for code in codes))
