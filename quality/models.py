from django.db import models


class Indicator(models.Model):
    code = models.CharField('Код', max_length=20, unique=True)
    name = models.CharField('Наименование', max_length=150)
    unit = models.CharField('Единица измерения', max_length=20, null=True, blank=True)
    indicator_type = models.CharField('Вид показателя', max_length=40)
    method_doc = models.ForeignKey(
        'core.NormativeDocument',
        on_delete=models.PROTECT,
        verbose_name='Методика измерения',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'indicator'
        verbose_name = 'Показатель'
        verbose_name_plural = 'Показатели'

    def __str__(self):
        return self.name


class ControlPoint(models.Model):
    code = models.CharField('Код', max_length=20, unique=True)
    name = models.CharField('Наименование', max_length=100)
    process_code = models.CharField('Код процесса', max_length=10, null=True, blank=True)

    class Meta:
        db_table = 'control_point'
        verbose_name = 'Точка контроля'
        verbose_name_plural = 'Точки контроля'

    def __str__(self):
        return self.name


class IndicatorNorm(models.Model):
    indicator = models.ForeignKey('Indicator', on_delete=models.PROTECT, verbose_name='Показатель')
    control_point = models.ForeignKey(
        'ControlPoint',
        on_delete=models.PROTECT,
        verbose_name='Точка контроля',
        null=True,
        blank=True,
    )
    item = models.ForeignKey(
        'core.Item',
        on_delete=models.PROTECT,
        verbose_name='Вид продукции',
        null=True,
        blank=True,
    )
    min_value = models.DecimalField(
        'Нижний предел',
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
    )
    max_value = models.DecimalField(
        'Верхний предел',
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
    )
    requirement_text = models.CharField('Требование (текстом)', max_length=300, null=True, blank=True)
    frequency = models.CharField('Периодичность контроля', max_length=100, null=True, blank=True)
    basis_doc = models.ForeignKey(
        'core.NormativeDocument',
        on_delete=models.PROTECT,
        verbose_name='Основание',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'indicator_norm'
        verbose_name = 'Норматив показателя'
        verbose_name_plural = 'Нормативы показателей'

    def __str__(self):
        return f'Норматив показателя №{self.pk}'


class Sample(models.Model):
    sample_no = models.CharField('Номер пробы', max_length=30, unique=True)
    batch = models.ForeignKey(
        'core.Batch',
        on_delete=models.PROTECT,
        verbose_name='Партия',
        related_name='samples',
        null=True,
        blank=True,
    )
    prototype = models.ForeignKey(
        'innovation.Prototype',
        on_delete=models.PROTECT,
        verbose_name='Опытный образец',
        related_name='samples',
        null=True,
        blank=True,
    )
    control_point = models.ForeignKey(
        'ControlPoint',
        on_delete=models.PROTECT,
        verbose_name='Точка контроля',
        null=True,
        blank=True,
    )
    sampled_at = models.DateTimeField('Дата и время отбора')
    sampled_by = models.ForeignKey('core.Employee', on_delete=models.PROTECT, verbose_name='Отборщик')
    amount = models.CharField('Объём пробы', max_length=30, null=True, blank=True)

    class Meta:
        db_table = 'sample'
        verbose_name = 'Проба'
        verbose_name_plural = 'Пробы'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(batch__isnull=False) | models.Q(prototype__isnull=False),
                name='chk_sample_basis',
            ),
        ]

    def __str__(self):
        return self.sample_no


class TestReport(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Черновик'
        SIGNED = 'signed', 'Подписан'

    report_no = models.CharField('Номер протокола', max_length=30, unique=True)
    sample = models.ForeignKey(
        'Sample',
        on_delete=models.PROTECT,
        verbose_name='Проба',
        related_name='reports',
    )
    report_type = models.CharField('Вид испытаний', max_length=30)
    tested_on = models.DateField('Дата испытаний')
    tester = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Испытатель',
        related_name='performed_reports',
    )
    checked_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Проверил (заведующий лабораторией)',
        related_name='checked_reports',
        null=True,
        blank=True,
    )
    conclusion = models.CharField('Заключение', max_length=30, null=True, blank=True)
    status = models.CharField('Статус', max_length=20, choices=Status, default=Status.DRAFT)

    class Meta:
        db_table = 'test_report'
        verbose_name = 'Протокол испытаний'
        verbose_name_plural = 'Протоколы испытаний'
        permissions = [('sign_testreport', 'Подписывать протоколы испытаний')]

    def __str__(self):
        return self.report_no


class TestResult(models.Model):
    report = models.ForeignKey(
        'TestReport',
        on_delete=models.PROTECT,
        verbose_name='Протокол испытаний',
        related_name='results',
    )
    indicator = models.ForeignKey('Indicator', on_delete=models.PROTECT, verbose_name='Показатель')
    value_num = models.DecimalField(
        'Значение (число)',
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
    )
    value_text = models.CharField('Значение (текст, оценка)', max_length=300, null=True, blank=True)
    min_value = models.DecimalField(
        'Нижний предел на момент испытания',
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
    )
    max_value = models.DecimalField(
        'Верхний предел на момент испытания',
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
    )
    is_compliant = models.BooleanField('Соответствует', null=True, blank=True)

    class Meta:
        db_table = 'test_result'
        verbose_name = 'Результат испытания'
        verbose_name_plural = 'Результаты испытаний'

    def __str__(self):
        return f'Результат испытания №{self.pk}'


class Measurement(models.Model):
    indicator = models.ForeignKey('Indicator', on_delete=models.PROTECT, verbose_name='Показатель')
    measured_at = models.DateTimeField('Дата и время замера')
    value_num = models.DecimalField('Значение', max_digits=12, decimal_places=4)
    batch = models.ForeignKey(
        'core.Batch',
        on_delete=models.PROTECT,
        verbose_name='Партия',
        null=True,
        blank=True,
    )
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Ёмкость / оборудование',
        null=True,
        blank=True,
    )
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.PROTECT,
        verbose_name='Участок / помещение',
        null=True,
        blank=True,
    )
    measured_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Кто измерил',
    )
    is_compliant = models.BooleanField('Соответствует нормативу', null=True, blank=True)
    report_no = models.CharField('Номер протокола замера', max_length=30, null=True, blank=True)
    note = models.CharField('Отклонение и принятые меры', max_length=500, null=True, blank=True)
    location = models.ForeignKey(
        'storage.StorageLocation',
        on_delete=models.PROTECT,
        verbose_name='Место хранения',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'measurement'
        verbose_name = 'Замер'
        verbose_name_plural = 'Замеры'

    def __str__(self):
        return f'Замер №{self.pk}'


class Nonconformity(models.Model):
    nc_no = models.CharField('Номер', max_length=30, unique=True)
    detected_at = models.DateTimeField('Дата и время выявления')
    detected_by = models.ForeignKey('core.Employee', on_delete=models.PROTECT, verbose_name='Выявил')
    source = models.CharField('Где выявлено', max_length=30)
    test_report = models.ForeignKey(
        'TestReport',
        on_delete=models.PROTECT,
        verbose_name='Протокол испытаний',
        null=True,
        blank=True,
    )
    measurement = models.ForeignKey(
        'Measurement',
        on_delete=models.PROTECT,
        verbose_name='Замер',
        null=True,
        blank=True,
    )
    description = models.CharField('Описание', max_length=1000)
    classification = models.CharField('Классификация', max_length=30, null=True, blank=True)
    act_no = models.CharField('Номер акта о несоответствии', max_length=30, null=True, blank=True)
    act_date = models.DateField('Дата акта', null=True, blank=True)
    status = models.CharField('Статус', max_length=30)

    class Meta:
        db_table = 'nonconformity'
        verbose_name = 'Несоответствие'
        verbose_name_plural = 'Несоответствия'

    def __str__(self):
        return self.nc_no


class NonconformityBatch(models.Model):
    nonconformity = models.ForeignKey(
        'Nonconformity',
        on_delete=models.PROTECT,
        verbose_name='Несоответствие',
    )
    batch = models.ForeignKey('core.Batch', on_delete=models.PROTECT, verbose_name='Партия')
    quantity = models.DecimalField('Количество', max_digits=12, decimal_places=3, null=True, blank=True)
    shipped = models.BooleanField('Уже отгружена', null=True, blank=True)

    class Meta:
        db_table = 'nonconformity_batch'
        verbose_name = 'Затронутая партия'
        verbose_name_plural = 'Затронутые партии'

    def __str__(self):
        return f'Затронутая партия №{self.pk}'


class NCDecision(models.Model):
    nonconformity = models.ForeignKey(
        'Nonconformity',
        on_delete=models.PROTECT,
        verbose_name='Несоответствие',
    )
    batch = models.ForeignKey(
        'core.Batch',
        on_delete=models.PROTECT,
        verbose_name='Партия',
        null=True,
        blank=True,
    )
    decision_type = models.CharField('Решение', max_length=40)
    approved_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Утвердил (руководитель производства)',
        related_name='approved_nc_decisions',
        null=True,
        blank=True,
    )
    approved_on = models.DateField('Дата утверждения', null=True, blank=True)
    executor = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Исполнитель',
        related_name='assigned_nc_decisions',
        null=True,
        blank=True,
    )
    done_on = models.DateField('Исполнено', null=True, blank=True)
    done_note = models.CharField('Отметка о выполнении', max_length=500, null=True, blank=True)
    checked_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Проверил (ОКК)',
        related_name='checked_nc_decisions',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'nc_decision'
        verbose_name = 'Решение по несоответствию'
        verbose_name_plural = 'Решения по несоответствиям'

    def __str__(self):
        return f'Решение по несоответствию №{self.pk}'


class CorrectiveAction(models.Model):
    nonconformity = models.ForeignKey(
        'Nonconformity',
        on_delete=models.PROTECT,
        verbose_name='Несоответствие',
        null=True,
        blank=True,
    )
    incident = models.ForeignKey(
        'Incident',
        on_delete=models.PROTECT,
        verbose_name='Происшествие',
        null=True,
        blank=True,
    )
    measurement = models.ForeignKey(
        'Measurement',
        on_delete=models.PROTECT,
        verbose_name='Замер с нарушением',
        null=True,
        blank=True,
    )
    cause = models.CharField('Причина', max_length=1000, null=True, blank=True)
    action_text = models.CharField('Мероприятие', max_length=1000)
    responsible = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Ответственный',
        related_name='assigned_actions',
    )
    due_date = models.DateField('Срок')
    done_on = models.DateField('Выполнено', null=True, blank=True)
    is_effective = models.BooleanField('Результативно', null=True, blank=True)
    checked_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Проверил',
        related_name='checked_actions',
        null=True,
        blank=True,
    )
    status = models.CharField('Статус', max_length=20)

    class Meta:
        db_table = 'corrective_action'
        verbose_name = 'Корректирующее мероприятие'
        verbose_name_plural = 'Корректирующие мероприятия'
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(nonconformity__isnull=False)
                    | models.Q(incident__isnull=False)
                    | models.Q(measurement__isnull=False)
                ),
                name='chk_corrective_action_basis',
            ),
        ]

    def __str__(self):
        return f'Корректирующее мероприятие №{self.pk}'


class BatchRelease(models.Model):
    batch = models.ForeignKey('core.Batch', on_delete=models.PROTECT, verbose_name='Партия')
    decision = models.CharField('Решение', max_length=30)
    reason = models.CharField('Причина удержания', max_length=500, null=True, blank=True)
    nonconformity = models.ForeignKey(
        'Nonconformity',
        on_delete=models.PROTECT,
        verbose_name='Несоответствие',
        null=True,
        blank=True,
    )
    decided_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Специалист ОТК',
    )
    decided_at = models.DateTimeField('Дата и время решения')

    class Meta:
        db_table = 'batch_release'
        verbose_name = 'Решение о выпуске партии'
        verbose_name_plural = 'Решения о выпуске партий'

    def __str__(self):
        return f'Решение о выпуске партии №{self.pk}'


class SanitationPlan(models.Model):
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Оборудование',
        null=True,
        blank=True,
    )
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.PROTECT,
        verbose_name='Участок',
        null=True,
        blank=True,
    )
    method_doc = models.ForeignKey(
        'core.NormativeDocument',
        on_delete=models.PROTECT,
        verbose_name='Карта мойки',
    )
    frequency = models.CharField('Периодичность', max_length=100)
    next_due_on = models.DateField('Следующая обработка', null=True, blank=True)
    approved_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Утвердил (руководитель производства)',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'sanitation_plan'
        verbose_name = 'График санитарной обработки'
        verbose_name_plural = 'Графики санитарной обработки'

    def __str__(self):
        return f'График санитарной обработки №{self.pk}'


class Sanitation(models.Model):
    plan = models.ForeignKey(
        'SanitationPlan',
        on_delete=models.PROTECT,
        verbose_name='График санитарной обработки',
        null=True,
        blank=True,
    )
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Оборудование',
        null=True,
        blank=True,
    )
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.PROTECT,
        verbose_name='Участок',
        null=True,
        blank=True,
    )
    is_unscheduled = models.BooleanField('Внеплановая')
    maintenance_work = models.ForeignKey(
        'maintenance.MaintenanceWork',
        on_delete=models.PROTECT,
        verbose_name='После ремонта (работа ТОиР)',
        null=True,
        blank=True,
    )
    performed_at = models.DateTimeField('Дата и время обработки')
    operator = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Исполнитель',
        related_name='performed_sanitations',
    )
    detergent = models.CharField(
        'Моющее / дезинфицирующее средство',
        max_length=100,
        null=True,
        blank=True,
    )
    concentration = models.CharField('Концентрация', max_length=30, null=True, blank=True)
    temperature = models.DecimalField(
        'Температура, °C',
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
    )
    duration_min = models.SmallIntegerField('Длительность, мин', null=True, blank=True)
    checked_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Проверил (санконтроль)',
        related_name='checked_sanitations',
        null=True,
        blank=True,
    )
    check_result = models.CharField('Результат проверки', max_length=20, null=True, blank=True)
    ready_status = models.CharField('Статус готовности', max_length=20)

    class Meta:
        db_table = 'sanitation'
        verbose_name = 'Санитарная обработка'
        verbose_name_plural = 'Санитарные обработки'

    def __str__(self):
        return f'Санитарная обработка №{self.pk}'


class OHSBriefing(models.Model):
    employee = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Работник',
        related_name='briefings',
    )
    briefing_type = models.CharField('Вид инструктажа', max_length=30)
    reason = models.CharField('Основание', max_length=200, null=True, blank=True)
    program_doc = models.ForeignKey(
        'core.NormativeDocument',
        on_delete=models.PROTECT,
        verbose_name='Программа инструктажа',
    )
    conducted_on = models.DateField('Дата проведения')
    instructor = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Инструктор',
        related_name='conducted_briefings',
    )
    knowledge_ok = models.BooleanField('Знания проверены')
    journal_ref = models.CharField(
        'Журнал и страница (бумажный оригинал)',
        max_length=50,
        null=True,
        blank=True,
    )
    next_due_on = models.DateField('Следующий инструктаж', null=True, blank=True)

    class Meta:
        db_table = 'ohs_briefing'
        verbose_name = 'Инструктаж по охране труда'
        verbose_name_plural = 'Инструктажи по охране труда'

    def __str__(self):
        return f'Инструктаж по охране труда №{self.pk}'


class WorkAdmission(models.Model):
    employee = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Работник',
        related_name='admissions',
    )
    work_type = models.CharField('Вид работ', max_length=150)
    briefing_ok = models.BooleanField('Инструктаж пройден', null=True, blank=True)
    training_ok = models.BooleanField('Обучение пройдено', null=True, blank=True)
    exam_ok = models.BooleanField('Проверка знаний пройдена', null=True, blank=True)
    internship_ok = models.BooleanField('Стажировка пройдена', null=True, blank=True)
    admitted = models.BooleanField('Допущен')
    decided_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Мастер',
        related_name='admission_decisions',
    )
    decided_on = models.DateField('Дата решения')

    class Meta:
        db_table = 'work_admission'
        verbose_name = 'Допуск к работе'
        verbose_name_plural = 'Допуски к работе'

    def __str__(self):
        return f'Допуск к работе №{self.pk}'


class Incident(models.Model):
    incident_no = models.CharField('Номер', max_length=30, unique=True)
    occurred_at = models.DateTimeField('Дата и время')
    department = models.ForeignKey('core.Department', on_delete=models.PROTECT, verbose_name='Место')
    injured = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Пострадавший',
        related_name='injury_incidents',
        null=True,
        blank=True,
    )
    reported_by = models.CharField('Кто сообщил', max_length=150, null=True, blank=True)
    description = models.TextField('Обстоятельства')
    category = models.CharField('Категория', max_length=30)
    status = models.CharField('Статус', max_length=20)
    act_no = models.CharField('Номер акта расследования', max_length=30, null=True, blank=True)
    act_approved_on = models.DateField('Акт утверждён', null=True, blank=True)
    commission_chair = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Председатель комиссии',
        related_name='chaired_incidents',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'incident'
        verbose_name = 'Происшествие'
        verbose_name_plural = 'Происшествия'

    def __str__(self):
        return self.incident_no


class IncidentNotice(models.Model):
    incident = models.ForeignKey('Incident', on_delete=models.PROTECT, verbose_name='Происшествие')
    addressee = models.CharField('Адресат', max_length=150)
    due_at = models.DateTimeField('Срок отправки', null=True, blank=True)
    sent_at = models.DateTimeField('Отправлено', null=True, blank=True)
    sent_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Отправил',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'incident_notice'
        verbose_name = 'Извещение о происшествии'
        verbose_name_plural = 'Извещения о происшествиях'

    def __str__(self):
        return f'Извещение о происшествии №{self.pk}'
