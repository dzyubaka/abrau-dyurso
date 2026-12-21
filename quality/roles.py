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
    'Регистрация отклонений': ('add_nonconformity',),
    'ОКК': ('view_nonconformity', 'add_nonconformity', 'change_nonconformity', 'view_testreport'),
    'Выпуск партий ОТК': (
        'view_testreport', 'view_nonconformity', 'view_batchrelease', 'add_batchrelease',
    ),
    'Просмотр решений ОТК': ('view_batchrelease',),
    'П3 · Регистрация санобработки': ('view_sanitationplan', 'view_sanitation', 'add_sanitation'),
    'П3 · Санитарный контроль': ('view_sanitationplan', 'view_sanitation', 'change_sanitation'),
}


def create_quality_roles(**kwargs):
    create_roles(app_label='quality', roles=ROLE_PERMISSIONS, **kwargs)
