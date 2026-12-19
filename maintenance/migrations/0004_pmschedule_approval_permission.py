from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('maintenance', '0003_maintenancework_permissions'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='pmschedule',
            options={
                'db_table': 'pm_schedule',
                'verbose_name': 'График ППР',
                'verbose_name_plural': 'Графики ППР',
                'permissions': [
                    ('approve_pmschedule', 'Утверждать график ППР'),
                ],
            },
        ),
    ]
