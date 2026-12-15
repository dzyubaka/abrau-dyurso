from core.roles import create_roles


STORAGE_VIEW_PERMISSIONS = (
    'view_storagelocation', 'view_stockoperation', 'view_storagecheck',
    'core.view_batchtransfer',
)

ROLE_PERMISSIONS = {
    'Приёмка и размещение': (
        *STORAGE_VIEW_PERMISSIONS,
        'add_stockoperation', 'add_storagecheck', 'core.change_batchtransfer',
    ),
    'Просмотр склада': STORAGE_VIEW_PERMISSIONS,
    'Контроль хранения': (
        *STORAGE_VIEW_PERMISSIONS,
        'control_storagecheck',
    ),
}


def create_storage_roles(**kwargs):
    create_roles(app_label='storage', roles=ROLE_PERMISSIONS, **kwargs)
