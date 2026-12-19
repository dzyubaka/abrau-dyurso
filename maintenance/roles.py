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
    ),
    'П2 · Калибровка': (
        'view_maintenancework', 'complete_maintenancework',
        'view_calibrationreport', 'add_calibrationreport',
    ),
    'П2 · Просмотр ТОиР': (
        'view_repairrequest', 'view_maintenancework', 'view_calibrationreport', 'view_downtime',
    ),
}


def create_maintenance_roles(using, apps=django_apps, **kwargs):
    create_roles(app_label='maintenance', roles=ROLE_PERMISSIONS, using=using, apps=apps, **kwargs)

    # The shared role helper intentionally leaves existing groups untouched.
    # P2's own groups, however, need newly introduced permissions after an
    # application update. Add only the declared permissions; retain manual extras.
    try:
        Group = apps.get_model('auth', 'Group')
        Permission = apps.get_model('auth', 'Permission')
    except LookupError:
        return

    required_codes = {code for codes in ROLE_PERMISSIONS.values() for code in codes}
    permissions = {
        permission.codename: permission
        for permission in Permission.objects.using(using).filter(
            content_type__app_label='maintenance',
            codename__in=required_codes,
        )
    }
    if required_codes != permissions.keys():
        return

    with transaction.atomic(using=using):
        for name, codes in ROLE_PERMISSIONS.items():
            group = Group.objects.using(using).filter(name=name).first()
            if group is not None:
                group.permissions.add(*(permissions[code] for code in codes))
