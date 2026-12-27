from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('production', '0002_processingcard_permissions'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='processingcard',
            options={
                'db_table': 'processing_card',
                'verbose_name': 'Карточка переработки',
                'verbose_name_plural': 'Карточки переработки',
                'permissions': [
                    ('register_crushing', 'Регистрировать дробление'),
                    ('start_fermentation', 'Запускать брожение'),
                    ('register_fermentationmeasurement', 'Регистрировать замеры брожения'),
                    ('finish_fermentation', 'Завершать брожение'),
                    ('authorize_pressing', 'Разрешать прессование'),
                    ('register_pressing', 'Регистрировать прессование'),
                    ('add_pomacetransfer', 'Оформлять передачу выжимки'),
                    ('confirm_pomacetransfer', 'Подтверждать получение выжимки'),
                ],
            },
        ),
    ]
