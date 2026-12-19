from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('maintenance', '0002_initial'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='maintenancework',
            options={
                'db_table': 'maintenance_work',
                'verbose_name': 'Работа ТОиР',
                'verbose_name_plural': 'Работы ТОиР',
                'permissions': [
                    ('complete_maintenancework', 'Фиксировать выполнение работы ТОиР'),
                    ('accept_maintenancework', 'Принимать работу ТОиР'),
                ],
            },
        ),
    ]
