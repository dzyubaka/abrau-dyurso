from django.db import models


class MaintenanceNorm(models.Model):
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Оборудование',
    )
    work_type = models.CharField('Вид работ', max_length=30)
    interval_days = models.SmallIntegerField('Периодичность, дней', null=True, blank=True)
    labor_hours = models.DecimalField(
        'Трудоёмкость, чел.-ч',
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
    )
    downtime_hours = models.DecimalField(
        'Плановый простой, ч',
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
    )
    doc = models.ForeignKey(
        'core.NormativeDocument',
        on_delete=models.PROTECT,
        verbose_name='Регламент / инструкция изготовителя',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'maintenance_norm'
        verbose_name = 'Норматив ТОиР'
        verbose_name_plural = 'Нормативы ТОиР'

    def __str__(self):
        return f'Норматив ТОиР №{self.pk}'


class PMSchedule(models.Model):
    period_start = models.DateField('Начало периода')
    period_end = models.DateField('Конец периода')
    version = models.SmallIntegerField('Редакция')
    compiled_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Составил (плановик)',
        related_name='compiled_schedules',
        null=True,
        blank=True,
    )
    approved_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Утвердил (главный механик)',
        related_name='approved_schedules',
        null=True,
        blank=True,
    )
    approved_on = models.DateField('Дата утверждения', null=True, blank=True)
    status = models.CharField('Статус', max_length=20)

    class Meta:
        db_table = 'pm_schedule'
        verbose_name = 'График ППР'
        verbose_name_plural = 'Графики ППР'
        permissions = [
            ('approve_pmschedule', 'Утверждать график ППР'),
        ]

    def __str__(self):
        return f'{self.period_start} — {self.period_end} · версия {self.version}'


class PMScheduleItem(models.Model):
    schedule = models.ForeignKey('PMSchedule', on_delete=models.PROTECT, verbose_name='График ППР')
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Оборудование',
    )
    norm = models.ForeignKey('MaintenanceNorm', on_delete=models.PROTECT, verbose_name='Норматив ТОиР')
    planned_date = models.DateField('Плановая дата')
    planned_labor_hours = models.DecimalField(
        'Плановая трудоёмкость, чел.-ч',
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
    )
    window_agreed = models.BooleanField('Окно согласовано с планом производства', null=True, blank=True)
    status = models.CharField('Статус', max_length=20)

    class Meta:
        db_table = 'pm_schedule_item'
        verbose_name = 'Позиция графика ППР'
        verbose_name_plural = 'Позиции графиков ППР'

    def __str__(self):
        return f'Позиция графика ППР №{self.pk}'


class RepairRequest(models.Model):
    request_no = models.CharField('Номер заявки', max_length=30, unique=True)
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Оборудование',
    )
    registered_at = models.DateTimeField('Дата и время регистрации')
    requested_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Заявитель (мастер цеха)',
    )
    failure_description = models.CharField('Описание отказа', max_length=1000)
    priority = models.CharField('Приоритет', max_length=20)
    status = models.CharField('Статус', max_length=20)

    class Meta:
        db_table = 'repair_request'
        verbose_name = 'Заявка на ремонт'
        verbose_name_plural = 'Заявки на ремонт'

    def __str__(self):
        return self.request_no


class MaintenanceWork(models.Model):
    work_no = models.CharField('Номер работы', max_length=30, unique=True)
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Оборудование',
    )
    work_type = models.CharField('Вид работ', max_length=30)
    schedule_item = models.ForeignKey(
        'PMScheduleItem',
        on_delete=models.PROTECT,
        verbose_name='Позиция графика ППР',
        null=True,
        blank=True,
    )
    request = models.ForeignKey(
        'RepairRequest',
        on_delete=models.PROTECT,
        verbose_name='Заявка на ремонт',
        null=True,
        blank=True,
    )
    assigned_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Назначил (главный механик)',
        related_name='assigned_works',
    )
    executor = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Исполнитель (механик, специалист КИПиА)',
        related_name='performed_works',
    )
    assigned_at = models.DateTimeField('Дата и время назначения')
    started_at = models.DateTimeField('Начало работ', null=True, blank=True)
    finished_at = models.DateTimeField('Окончание работ', null=True, blank=True)
    labor_hours_fact = models.DecimalField(
        'Трудозатраты, чел.-ч',
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
    )
    result_description = models.CharField('Выполненные работы', max_length=1000, null=True, blank=True)
    act_no = models.CharField('Номер акта выполненных работ', max_length=30, null=True, blank=True)
    accepted_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Принял',
        related_name='accepted_works',
        null=True,
        blank=True,
    )
    accepted_at = models.DateTimeField('Дата и время приёмки', null=True, blank=True)
    status = models.CharField('Статус', max_length=20)

    class Meta:
        db_table = 'maintenance_work'
        verbose_name = 'Работа ТОиР'
        verbose_name_plural = 'Работы ТОиР'
        permissions = [
            ('complete_maintenancework', 'Фиксировать выполнение работы ТОиР'),
            ('accept_maintenancework', 'Принимать работу ТОиР'),
        ]

    def __str__(self):
        return self.work_no


class CalibrationReport(models.Model):
    report_no = models.CharField('Номер протокола', max_length=30, unique=True)
    work = models.ForeignKey('MaintenanceWork', on_delete=models.PROTECT, verbose_name='Работа ТОиР')
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Средство измерения',
    )
    method_doc = models.ForeignKey(
        'core.NormativeDocument',
        on_delete=models.PROTECT,
        verbose_name='Методика калибровки',
    )
    calibrated_on = models.DateField('Дата калибровки')
    executor = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Специалист КИПиА',
    )
    result = models.CharField('Результат', max_length=20)
    error_value = models.CharField('Погрешность', max_length=50, null=True, blank=True)
    next_due_on = models.DateField('Следующая калибровка', null=True, blank=True)

    class Meta:
        db_table = 'calibration_report'
        verbose_name = 'Протокол калибровки'
        verbose_name_plural = 'Протоколы калибровки'

    def __str__(self):
        return self.report_no


class Downtime(models.Model):
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Оборудование',
    )
    started_at = models.DateTimeField('Начало простоя')
    finished_at = models.DateTimeField('Окончание простоя', null=True, blank=True)
    reason = models.CharField('Причина', max_length=30)
    request = models.ForeignKey(
        'RepairRequest',
        on_delete=models.PROTECT,
        verbose_name='Заявка на ремонт',
        null=True,
        blank=True,
    )
    work = models.ForeignKey(
        'MaintenanceWork',
        on_delete=models.PROTECT,
        verbose_name='Работа ТОиР',
        null=True,
        blank=True,
    )
    sanitation = models.ForeignKey(
        'quality.Sanitation',
        on_delete=models.PROTECT,
        verbose_name='Санитарная обработка',
        null=True,
        blank=True,
    )
    recorded_by = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Зафиксировал (мастер цеха)',
    )

    class Meta:
        db_table = 'downtime'
        verbose_name = 'Простой оборудования'
        verbose_name_plural = 'Простои оборудования'

    def __str__(self):
        return f'Простой оборудования №{self.pk}'
