from django.db import models


class ProductIdea(models.Model):
    idea_no = models.CharField('Номер в реестре', max_length=30, unique=True)
    received_on = models.DateField('Дата поступления')
    source = models.CharField('Источник', max_length=40)
    source_doc_ref = models.CharField(
        'Документ-источник (ссылка)',
        max_length=300,
        null=True,
        blank=True,
    )
    initiator = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Инициатор',
        related_name='proposed_ideas',
        null=True,
        blank=True,
    )
    initiator_department = models.ForeignKey(
        'core.Department',
        on_delete=models.PROTECT,
        verbose_name='Подразделение-инициатор',
        null=True,
        blank=True,
    )
    title = models.CharField('Название', max_length=200)
    description = models.TextField('Описание продукта', null=True, blank=True)
    target_audience = models.CharField('Целевая аудитория', max_length=300, null=True, blank=True)
    expected_result = models.CharField('Ожидаемый результат', max_length=500, null=True, blank=True)
    category = models.CharField('Категория / сегмент', max_length=100, null=True, blank=True)
    manager = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Менеджер по развитию продукта',
        related_name='managed_ideas',
    )
    status = models.CharField('Статус', max_length=20)
    notified_on = models.DateField('Инициатор уведомлён', null=True, blank=True)

    class Meta:
        db_table = 'product_idea'
        verbose_name = 'Идея нового продукта'
        verbose_name_plural = 'Идеи новых продуктов'

    def __str__(self):
        return self.idea_no


class IdeaAssessment(models.Model):
    idea = models.ForeignKey(
        'ProductIdea',
        on_delete=models.PROTECT,
        verbose_name='Идея нового продукта',
    )
    demand_note = models.CharField('Оценка спроса', max_length=500, null=True, blank=True)
    assortment_note = models.CharField(
        'Соответствие ассортиментной стратегии',
        max_length=500,
        null=True,
        blank=True,
    )
    production_note = models.CharField(
        'Производственные возможности',
        max_length=500,
        null=True,
        blank=True,
    )
    unit_cost = models.DecimalField(
        'Оценка себестоимости, руб./ед.',
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
    )
    duration_months = models.SmallIntegerField('Срок реализации, мес.', null=True, blank=True)
    conclusion = models.CharField('Вывод', max_length=500)
    author = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Автор',
        related_name='idea_assessments',
    )
    approved_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Утвердил',
        related_name='approved_assessments',
        null=True,
        blank=True,
    )
    approved_on = models.DateField('Дата утверждения', null=True, blank=True)

    class Meta:
        db_table = 'idea_assessment'
        verbose_name = 'Экспертное заключение по идее'
        verbose_name_plural = 'Экспертные заключения по идеям'

    def __str__(self):
        return f'Экспертное заключение по идее №{self.pk}'


class CommitteeMeeting(models.Model):
    protocol_no = models.CharField('Номер протокола', max_length=30, unique=True)
    meeting_date = models.DateField('Дата заседания')
    chair = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Председатель',
        related_name='chaired_meetings',
    )
    secretary = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Секретарь',
        related_name='recorded_meetings',
    )

    class Meta:
        db_table = 'committee_meeting'
        verbose_name = 'Заседание продуктового комитета'
        verbose_name_plural = 'Заседания продуктового комитета'

    def __str__(self):
        return self.protocol_no


class CommitteeDecision(models.Model):
    meeting = models.ForeignKey('CommitteeMeeting', on_delete=models.PROTECT, verbose_name='Заседание')
    idea = models.ForeignKey(
        'ProductIdea',
        on_delete=models.PROTECT,
        verbose_name='Идея нового продукта',
    )
    decision = models.CharField('Решение', max_length=20)
    rationale = models.CharField('Обоснование', max_length=500, null=True, blank=True)

    class Meta:
        db_table = 'committee_decision'
        verbose_name = 'Решение комитета по идее'
        verbose_name_plural = 'Решения комитета по идеям'

    def __str__(self):
        return f'Решение комитета по идее №{self.pk}'


class ProductProject(models.Model):
    project_no = models.CharField('Номер проекта', max_length=30, unique=True)
    idea = models.ForeignKey(
        'ProductIdea',
        on_delete=models.PROTECT,
        verbose_name='Идея нового продукта',
    )
    decision = models.ForeignKey(
        'CommitteeDecision',
        on_delete=models.PROTECT,
        verbose_name='Решение об одобрении',
    )
    manager = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Менеджер по развитию продукта',
        related_name='managed_projects',
    )
    cost_limit = models.DecimalField(
        'Ограничение себестоимости, руб./ед.',
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
    )
    deadline = models.DateField('Срок выпуска', null=True, blank=True)
    assignment_approved_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Задание утвердил',
        related_name='approved_assignments',
        null=True,
        blank=True,
    )
    assignment_approved_on = models.DateField('Дата утверждения задания', null=True, blank=True)
    item = models.ForeignKey(
        'core.Item',
        on_delete=models.PROTECT,
        verbose_name='Позиция номенклатуры (итоговая карточка)',
        null=True,
        blank=True,
    )
    release_approved_on = models.DateField('Решение о подготовке к выпуску', null=True, blank=True)
    handed_over_on = models.DateField('Передан в производство', null=True, blank=True)
    status = models.CharField('Статус', max_length=30)

    class Meta:
        db_table = 'product_project'
        verbose_name = 'Проект нового продукта'
        verbose_name_plural = 'Проекты новых продуктов'

    def __str__(self):
        return self.project_no


class ProductRequirement(models.Model):
    project = models.ForeignKey(
        'ProductProject',
        on_delete=models.PROTECT,
        verbose_name='Проект нового продукта',
    )
    req_type = models.CharField('Вид требования', max_length=30)
    req_text = models.CharField('Содержание', max_length=1000)
    basis_doc = models.ForeignKey(
        'core.NormativeDocument',
        on_delete=models.PROTECT,
        verbose_name='Нормативное основание',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'product_requirement'
        verbose_name = 'Требование к продукту'
        verbose_name_plural = 'Требования к продукту'

    def __str__(self):
        return f'Требование к продукту №{self.pk}'


class Recipe(models.Model):
    recipe_no = models.CharField('Номер рецептуры', max_length=30)
    version = models.SmallIntegerField('Версия')
    project = models.ForeignKey(
        'ProductProject',
        on_delete=models.PROTECT,
        verbose_name='Проект нового продукта',
        null=True,
        blank=True,
    )
    item = models.ForeignKey(
        'core.Item',
        on_delete=models.PROTECT,
        verbose_name='Продукт',
        null=True,
        blank=True,
    )
    status = models.CharField('Статус', max_length=20)
    developed_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Разработал (технолог)',
        related_name='developed_recipes',
    )
    approved_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Утвердил (главный технолог)',
        related_name='approved_recipes',
        null=True,
        blank=True,
    )
    approved_on = models.DateField('Дата утверждения', null=True, blank=True)

    class Meta:
        db_table = 'recipe'
        verbose_name = 'Рецептура'
        verbose_name_plural = 'Рецептуры'
        constraints = [
            models.UniqueConstraint(fields=['recipe_no', 'version'], name='uq_recipe_recipe_no_version'),
        ]

    def __str__(self):
        return f'{self.recipe_no} · версия {self.version}'


class RecipeComponent(models.Model):
    recipe = models.ForeignKey('Recipe', on_delete=models.PROTECT, verbose_name='Рецептура')
    item = models.ForeignKey(
        'core.Item',
        on_delete=models.PROTECT,
        verbose_name='Виноматериал / ингредиент',
    )
    quantity = models.DecimalField('Количество на единицу продукта', max_digits=12, decimal_places=4)
    share_pct = models.DecimalField('Доля, %', max_digits=5, decimal_places=2, null=True, blank=True)

    class Meta:
        db_table = 'recipe_component'
        verbose_name = 'Компонент рецептуры'
        verbose_name_plural = 'Компоненты рецептур'

    def __str__(self):
        return f'Компонент рецептуры №{self.pk}'


class Prototype(models.Model):
    project = models.ForeignKey(
        'ProductProject',
        on_delete=models.PROTECT,
        verbose_name='Проект нового продукта',
    )
    recipe = models.ForeignKey('Recipe', on_delete=models.PROTECT, verbose_name='Рецептура')
    version_no = models.SmallIntegerField('Номер версии')
    made_on = models.DateField('Дата изготовления')
    made_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Изготовил (технолог)',
    )
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Пилотная ёмкость',
        null=True,
        blank=True,
    )
    description = models.CharField('Описание версии', max_length=500, null=True, blank=True)
    status = models.CharField('Статус', max_length=30)

    class Meta:
        db_table = 'prototype'
        verbose_name = 'Опытный образец'
        verbose_name_plural = 'Опытные образцы'
        constraints = [
            models.UniqueConstraint(
                fields=['project', 'version_no'], name='uq_prototype_project_id_version_no',
            ),
        ]

    def __str__(self):
        return f'Проект №{self.project_id} · образец {self.version_no}'


class PackageLayout(models.Model):
    project = models.ForeignKey(
        'ProductProject',
        on_delete=models.PROTECT,
        verbose_name='Проект нового продукта',
    )
    version = models.SmallIntegerField('Версия')
    label_text = models.TextField('Текст маркировки', null=True, blank=True)
    file_ref = models.CharField('Файл макета', max_length=300, null=True, blank=True)
    designer = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Дизайнер / маркетолог',
        null=True,
        blank=True,
    )
    status = models.CharField('Статус', max_length=20)

    class Meta:
        db_table = 'package_layout'
        verbose_name = 'Макет упаковки и маркировки'
        verbose_name_plural = 'Макеты упаковки и маркировки'

    def __str__(self):
        return f'Макет упаковки и маркировки №{self.pk}'


class PrototypeConclusion(models.Model):
    prototype = models.ForeignKey('Prototype', on_delete=models.PROTECT, verbose_name='Опытный образец')
    conclusion = models.CharField('Вывод', max_length=30)
    issued_on = models.DateField('Дата')
    approved_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Утвердил (начальник лаборатории)',
    )
    note = models.CharField('Пояснение', max_length=500, null=True, blank=True)

    class Meta:
        db_table = 'prototype_conclusion'
        verbose_name = 'Заключение по испытаниям образца'
        verbose_name_plural = 'Заключения по испытаниям образцов'

    def __str__(self):
        return f'Заключение по испытаниям образца №{self.pk}'


class PrototypeRemark(models.Model):
    prototype = models.ForeignKey('Prototype', on_delete=models.PROTECT, verbose_name='Опытный образец')
    remark_type = models.CharField('Вид замечания', max_length=30)
    remark_text = models.CharField('Содержание', max_length=1000)
    author = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Автор (служба качества)',
    )
    status = models.CharField('Статус', max_length=20)

    class Meta:
        db_table = 'prototype_remark'
        verbose_name = 'Замечание к образцу'
        verbose_name_plural = 'Замечания к образцам'

    def __str__(self):
        return f'Замечание к образцу №{self.pk}'


class ChangeRequest(models.Model):
    request_no = models.CharField('Номер заявки', max_length=30, unique=True)
    project = models.ForeignKey(
        'ProductProject',
        on_delete=models.PROTECT,
        verbose_name='Проект нового продукта',
    )
    subject = models.CharField('Предмет изменения', max_length=30)
    description = models.CharField('Описание изменения', max_length=1000)
    initiator = models.ForeignKey('core.Employee', on_delete=models.PROTECT, verbose_name='Инициатор')
    created_on = models.DateField('Дата')
    status = models.CharField('Статус', max_length=20)

    class Meta:
        db_table = 'change_request'
        verbose_name = 'Заявка на изменение продукта'
        verbose_name_plural = 'Заявки на изменение продукта'

    def __str__(self):
        return self.request_no
