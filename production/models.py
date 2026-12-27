from django.db import models


class TechCard(models.Model):
    doc = models.ForeignKey(
        'core.NormativeDocument',
        on_delete=models.PROTECT,
        verbose_name='Документ (номер, редакция, утверждение)',
    )
    route = models.CharField('Технологический маршрут', max_length=150)
    item = models.ForeignKey(
        'core.Item',
        on_delete=models.PROTECT,
        verbose_name='Сырьё (сорт винограда)',
        null=True,
        blank=True,
    )
    destemming = models.BooleanField('Отделять гребни', null=True, blank=True)
    ferm_temp_min = models.DecimalField(
        'Температура брожения от, °C',
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    ferm_temp_max = models.DecimalField(
        'Температура брожения до, °C',
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    ferm_days_plan = models.SmallIntegerField(
        'Плановая длительность брожения, сут',
        null=True,
        blank=True,
    )
    press_criteria = models.CharField(
        'Критерии разрешения прессования',
        max_length=300,
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'tech_card'
        verbose_name = 'Технологическая карта'
        verbose_name_plural = 'Технологические карты'

    def __str__(self):
        return f'{self.route} (№{self.pk})'


class TechCardMaterial(models.Model):
    tech_card = models.ForeignKey(
        'TechCard',
        on_delete=models.PROTECT,
        verbose_name='Технологическая карта',
    )
    item = models.ForeignKey('core.Item', on_delete=models.PROTECT, verbose_name='Материал')
    rate = models.DecimalField('Норма на 1 т винограда', max_digits=10, decimal_places=4)
    stage = models.CharField('Стадия внесения', max_length=30, null=True, blank=True)

    class Meta:
        db_table = 'tech_card_material'
        verbose_name = 'Норма расхода материала'
        verbose_name_plural = 'Нормы расхода материалов'

    def __str__(self):
        return f'Норма расхода материала №{self.pk}'


class ProcessingCard(models.Model):
    card_no = models.CharField('Номер карточки', max_length=30, unique=True)
    grape_batch = models.ForeignKey(
        'core.Batch',
        on_delete=models.PROTECT,
        verbose_name='Принятая партия винограда',
    )
    tech_card = models.ForeignKey(
        'TechCard',
        on_delete=models.PROTECT,
        verbose_name='Технологическая карта',
    )
    tank = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Ёмкость брожения',
        null=True,
        blank=True,
    )
    technologist = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Технолог',
        related_name='technologist_cards',
    )
    operator = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Оператор',
        related_name='operator_cards',
    )
    created_at = models.DateTimeField('Дата и время создания')
    press_allowed_at = models.DateTimeField('Прессование разрешено', null=True, blank=True)
    press_allowed_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Разрешил прессование',
        related_name='press_authorizations',
        null=True,
        blank=True,
    )
    status = models.CharField('Статус', max_length=30)

    class Meta:
        db_table = 'processing_card'
        verbose_name = 'Карточка переработки'
        permissions = [
            ('register_crushing', 'Регистрировать дробление'),
            ('start_fermentation', 'Запускать брожение'),
            ('register_fermentationmeasurement', 'Регистрировать замеры брожения'),
            ('finish_fermentation', 'Завершать брожение'),
            ('authorize_pressing', 'Разрешать прессование'),
            ('register_pressing', 'Регистрировать прессование'),
            ('add_pomacetransfer', 'Оформлять передачу выжимки'),
            ('confirm_pomacetransfer', 'Подтверждать получение выжимки'),
        ]
        verbose_name_plural = 'Карточки переработки'

    def __str__(self):
        return self.card_no


class ProcessOperation(models.Model):
    card = models.ForeignKey(
        'ProcessingCard',
        on_delete=models.PROTECT,
        verbose_name='Карточка переработки',
        related_name='operations',
    )
    operation_type = models.CharField('Вид операции', max_length=30)
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Оборудование',
        null=True,
        blank=True,
    )
    started_at = models.DateTimeField('Начало')
    finished_at = models.DateTimeField('Окончание', null=True, blank=True)
    operator = models.ForeignKey('core.Employee', on_delete=models.PROTECT, verbose_name='Оператор')
    act_no = models.CharField('Номер акта прессования', max_length=30, null=True, blank=True)
    note = models.CharField('Отклонения, примечание', max_length=500, null=True, blank=True)

    class Meta:
        db_table = 'process_operation'
        verbose_name = 'Технологическая операция'
        verbose_name_plural = 'Технологические операции'

    def __str__(self):
        return f'Технологическая операция №{self.pk}'


class MaterialUsage(models.Model):
    operation = models.ForeignKey(
        'ProcessOperation',
        on_delete=models.PROTECT,
        verbose_name='Технологическая операция',
    )
    item = models.ForeignKey('core.Item', on_delete=models.PROTECT, verbose_name='Материал')
    material_batch = models.ForeignKey(
        'core.Batch',
        on_delete=models.PROTECT,
        verbose_name='Партия материала',
        null=True,
        blank=True,
    )
    quantity = models.DecimalField('Количество', max_digits=12, decimal_places=3)

    class Meta:
        db_table = 'material_usage'
        verbose_name = 'Расход материала'
        verbose_name_plural = 'Расход материалов'

    def __str__(self):
        return f'Расход материала №{self.pk}'
