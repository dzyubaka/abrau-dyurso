from django.apps import apps as django_apps
from django.db import transaction

from core.roles import create_roles


ROLE_PERMISSIONS = {
    'П1 · Технолог': (
        'view_techcard', 'view_techcardmaterial', 'view_processingcard',
        'add_processingcard', 'view_processoperation', 'view_materialusage',
        'core.view_batch', 'core.view_item', 'core.view_equipment',
        'core.view_employee', 'core.view_normativedocument',
        'maintenance.view_maintenancework', 'quality.view_sanitation',
        'quality.view_indicator', 'quality.view_controlpoint', 'quality.view_indicatornorm',
        'quality.view_measurement', 'quality.view_sample', 'quality.view_testreport',
        'quality.view_nonconformity', 'authorize_pressing', 'core.view_batchtransfer',
    ),
    'П1 · Оператор': (
        'view_techcard', 'view_techcardmaterial', 'view_processingcard',
        'view_processoperation', 'view_materialusage', 'add_materialusage', 'register_crushing',
        'start_fermentation', 'register_fermentationmeasurement', 'finish_fermentation',
        'register_pressing', 'add_pomacetransfer',
        'core.view_batchtransfer',
        'core.view_batch', 'core.view_item', 'core.view_equipment', 'core.view_normativedocument',
        'maintenance.view_maintenancework', 'quality.view_sanitation',
        'quality.view_indicator', 'quality.view_controlpoint', 'quality.view_indicatornorm',
        'quality.view_measurement', 'quality.view_sample', 'quality.view_testreport',
        'quality.view_nonconformity',
    ),
    'П1 · Лаборант': (
        'view_techcard', 'view_processingcard', 'view_processoperation',
        'register_fermentationmeasurement', 'core.view_batch',
        'core.view_item', 'core.view_equipment', 'core.view_normativedocument',
        'maintenance.view_maintenancework', 'quality.view_sanitation',
        'quality.view_indicator', 'quality.view_controlpoint', 'quality.view_indicatornorm',
        'quality.view_measurement', 'quality.view_sample', 'quality.view_testreport',
        'quality.view_nonconformity',
    ),
    'П1 · Просмотр': (
        'view_techcard', 'view_techcardmaterial', 'view_processingcard',
        'view_processoperation', 'view_materialusage', 'core.view_batch',
        'core.view_item', 'core.view_equipment', 'core.view_employee',
        'core.view_normativedocument', 'maintenance.view_maintenancework',
        'quality.view_sanitation', 'quality.view_indicator', 'quality.view_controlpoint',
        'quality.view_indicatornorm', 'quality.view_measurement', 'quality.view_sample',
        'quality.view_testreport', 'quality.view_nonconformity', 'core.view_batchtransfer',
    ),
    'П1 · Получатель выжимки': (
        'confirm_pomacetransfer', 'core.view_department', 'core.view_batch', 'core.view_batchtransfer',
    ),
}


def create_production_roles(using, apps=django_apps, **kwargs):
    create_roles(app_label='production', roles=ROLE_PERMISSIONS, using=using, apps=apps, **kwargs)

    try:
        Group = apps.get_model('auth', 'Group')
        Permission = apps.get_model('auth', 'Permission')
    except LookupError:
        return

    required = {}
    for codes in ROLE_PERMISSIONS.values():
        for code in codes:
            required[code] = tuple(code.split('.', 1)) if '.' in code else ('production', code)

    from django.db.models import Q

    query = Q()
    for app_label, codename in set(required.values()):
        query |= Q(content_type__app_label=app_label, codename=codename)
    permissions = {
        (permission.content_type.app_label, permission.codename): permission
        for permission in Permission.objects.using(using).filter(query)
    }
    if set(required.values()) != permissions.keys():
        return

    with transaction.atomic(using=using):
        for name, codes in ROLE_PERMISSIONS.items():
            group = Group.objects.using(using).filter(name=name).first()
            if group is not None:
                group.permissions.add(*(permissions[required[code]] for code in codes))
