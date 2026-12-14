from core.roles import create_roles


LAB_PERMISSIONS = (
    'view_controlpoint', 'view_indicator', 'view_indicatornorm',
    'view_measurement', 'add_measurement', 'view_sample', 'add_sample',
    'view_testreport', 'add_testreport', 'add_testresult',
)

ROLE_PERMISSIONS = {
    'Ввод лабораторных данных': LAB_PERMISSIONS,
    'Заведующий лабораторией': (*LAB_PERMISSIONS, 'sign_testreport'),
    'Просмотр протоколов': ('view_testreport',),
}


def create_quality_roles(**kwargs):
    create_roles(app_label='quality', roles=ROLE_PERMISSIONS, **kwargs)
