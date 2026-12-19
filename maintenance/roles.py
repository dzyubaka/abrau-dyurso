from django.apps import apps as django_apps
from django.db import transaction

from core.roles import create_roles


ROLE_PERMISSIONS = {
    'П2 · Регистрация заявок и простоев': (
        'view_repairrequest', 'add_repairrequest', 'view_maintenancework',
        'view_downtime', 'add_downtime', 'change_downtime',
    ),
    'П2 · Выполнение ТОиР': (
        'view_maintenancework', 'complete_maintenancework', 'view_calibrationreport',
    ),
    'П2 · Назначение и приёмка ТОиР': (
        'view_repairrequest', 'view_maintenancework', 'add_maintenancework',
        'accept_maintenancework', 'view_calibrationreport', 'view_downtime',
        'view_maintenancenorm', 'view_pmschedule', 'view_pmscheduleitem', 'approve_pmschedule',
    ),
    'П2 · Калибровка': (
        'view_maintenancework', 'complete_maintenancework',
        'view_calibrationreport', 'add_calibrationreport',
    ),
    'П2 · Просмотр ТОиР': (
        'view_repairrequest', 'view_maintenancework', 'view_calibrationreport', 'view_downtime',
        'view_pmschedule', 'view_pmscheduleitem', 'view_maintenancenorm',
    ),
    'П2 · Планирование ТОиР': (
        'view_maintenancenorm', 'add_maintenancenorm',
        'view_pmschedule', 'add_pmschedule',
        'view_pmscheduleitem', 'add_pmscheduleitem',
        'core.view_equipment', 'core.view_normativedocument',
    ),
}


def create_maintenance_roles(using, apps=django_apps, **kwargs):
    create_roles(app_label='maintenance', roles=ROLE_PERMISSIONS, using=using, apps=apps, **kwargs)

    # Keep manual permissions while adding every declared maintenance/core right
    # to existing P2 groups after an application update.
    try:
        Group = apps.get_model('auth', 'Group')
        Permission = apps.get_model('auth', 'Permission')
    except LookupError:
        return

    required = {}
    for codes in ROLE_PERMISSIONS.values():
        for code in codes:
            required[code] = tuple(code.split('.', 1)) if '.' in code else ('maintenance', code)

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
