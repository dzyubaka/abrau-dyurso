from django.conf import settings
from django.db import models


class Department(models.Model):
    code = models.CharField('Код подразделения', max_length=20, unique=True)
    name = models.CharField('Наименование', max_length=200)
    dept_type = models.CharField('Вид подразделения', max_length=30)
    parent = models.ForeignKey(
        'self',
        on_delete=models.PROTECT,
        verbose_name='Вышестоящее подразделение',
        related_name='children',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'department'
        verbose_name = 'Подразделение'
        verbose_name_plural = 'Подразделения'

    def __str__(self):
        return f'{self.code} · {self.name}'


class Employee(models.Model):
    personnel_no = models.CharField('Табельный номер', max_length=20, unique=True)
    full_name = models.CharField('ФИО', max_length=150)
    position = models.CharField('Должность', max_length=100)
    department = models.ForeignKey('Department', on_delete=models.PROTECT, verbose_name='Подразделение')
    is_active = models.BooleanField('Работает', default=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        verbose_name='Учётная запись',
        related_name='employee',
        null=True,
        blank=True,
    )

    class Meta:
        db_table = 'employee'
        verbose_name = 'Сотрудник'
        verbose_name_plural = 'Сотрудники'

    def __str__(self):
        return f'{self.personnel_no} · {self.full_name}'


class Item(models.Model):
    code = models.CharField('Код', max_length=30, unique=True)
    name = models.CharField('Наименование', max_length=200)
    item_type = models.CharField('Вид', max_length=30)
    unit = models.CharField('Единица измерения', max_length=10)
    shelf_life_days = models.SmallIntegerField('Срок хранения (годности), сут.', null=True, blank=True)
    is_active = models.BooleanField('Используется', default=True)

    class Meta:
        db_table = 'item'
        verbose_name = 'Номенклатура'
        verbose_name_plural = 'Номенклатура'

    def __str__(self):
        return f'{self.code} · {self.name}'


class Equipment(models.Model):
    inventory_no = models.CharField('Инвентарный номер', max_length=30, unique=True)
    name = models.CharField('Наименование', max_length=200)
    equipment_type = models.CharField('Вид оборудования', max_length=40)
    model = models.CharField('Модель', max_length=100, null=True, blank=True)
    manufacturer = models.CharField('Изготовитель', max_length=150, null=True, blank=True)
    serial_no = models.CharField('Заводской номер', max_length=50, null=True, blank=True)
    commissioned_on = models.DateField('Дата ввода в эксплуатацию', null=True, blank=True)
    department = models.ForeignKey(
        'Department',
        on_delete=models.PROTECT,
        verbose_name='Место установки',
    )
    capacity = models.DecimalField(
        'Вместимость / производительность',
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
    )
    capacity_unit = models.CharField('Единица вместимости', max_length=20, null=True, blank=True)
    is_measuring = models.BooleanField('Средство измерения (калибруется)', default=False)
    calibration_interval_m = models.SmallIntegerField(
        'Межкалибровочный интервал, мес.',
        null=True,
        blank=True,
    )
    status = models.CharField('Состояние', max_length=30)

    class Meta:
        db_table = 'equipment'
        verbose_name = 'Оборудование'
        verbose_name_plural = 'Оборудование'

    def __str__(self):
        return f'{self.inventory_no} · {self.name}'


class Batch(models.Model):
    batch_no = models.CharField('Номер партии', max_length=30, unique=True)
    item = models.ForeignKey(
        'Item',
        on_delete=models.PROTECT,
        verbose_name='Номенклатура (что в партии)',
    )
    quantity = models.DecimalField('Количество', max_digits=12, decimal_places=3)
    harvest_year = models.SmallIntegerField('Год урожая', null=True, blank=True)
    created_at = models.DateTimeField('Дата и время образования')
    equipment = models.ForeignKey(
        'Equipment',
        on_delete=models.PROTECT,
        verbose_name='Ёмкость нахождения',
        null=True,
        blank=True,
    )
    department = models.ForeignKey(
        'Department',
        on_delete=models.PROTECT,
        verbose_name='Участок / склад нахождения',
        null=True,
        blank=True,
    )
    expiry_date = models.DateField('Годен до', null=True, blank=True)
    status = models.CharField('Статус', max_length=30)

    class Meta:
        db_table = 'batch'
        verbose_name = 'Партия'
        verbose_name_plural = 'Партии'

    def __str__(self):
        return self.batch_no


class BatchLink(models.Model):
    source_batch = models.ForeignKey(
        'Batch',
        on_delete=models.PROTECT,
        verbose_name='Исходная партия',
        related_name='outgoing_links',
    )
    result_batch = models.ForeignKey(
        'Batch',
        on_delete=models.PROTECT,
        verbose_name='Полученная партия',
        related_name='incoming_links',
    )
    operation = models.ForeignKey(
        'production.ProcessOperation',
        on_delete=models.PROTECT,
        verbose_name='Технологическая операция',
        null=True,
        blank=True,
    )
    quantity = models.DecimalField(
        'Использованное количество исходной партии',
        max_digits=12,
        decimal_places=3,
    )

    class Meta:
        db_table = 'batch_link'
        verbose_name = 'Связь партий (прослеживаемость)'
        verbose_name_plural = 'Связи партий'

    def __str__(self):
        return f'#{self.source_batch_id} → #{self.result_batch_id}'


class NormativeDocument(models.Model):
    doc_type = models.CharField('Вид документа', max_length=40)
    doc_number = models.CharField('Номер', max_length=50, null=True, blank=True)
    title = models.CharField('Наименование', max_length=300)
    version = models.CharField('Редакция', max_length=20, null=True, blank=True)
    approved_on = models.DateField('Дата утверждения', null=True, blank=True)
    approved_by = models.ForeignKey(
        'Employee',
        on_delete=models.PROTECT,
        verbose_name='Утвердил',
        null=True,
        blank=True,
    )
    status = models.CharField('Статус', max_length=20)
    file_ref = models.CharField('Ссылка на файл', max_length=300, null=True, blank=True)

    class Meta:
        db_table = 'normative_doc'
        verbose_name = 'Нормативный документ'
        verbose_name_plural = 'Нормативные документы'

    def __str__(self):
        return self.title


class Approval(models.Model):
    object_type = models.CharField('Вид документа (таблица)', max_length=64)
    object_id = models.BigIntegerField('Идентификатор документа')
    employee = models.ForeignKey('Employee', on_delete=models.PROTECT, verbose_name='Сотрудник')
    approval_role = models.CharField('Роль', max_length=20)
    decision = models.CharField('Решение', max_length=20)
    decided_at = models.DateTimeField('Дата и время решения')
    comment = models.CharField('Комментарий', max_length=500, null=True, blank=True)

    class Meta:
        db_table = 'approval'
        verbose_name = 'Согласование документа'
        verbose_name_plural = 'Согласования документов'

    def __str__(self):
        return f'Согласование документа №{self.pk}'


class AuditLog(models.Model):
    logged_at = models.DateTimeField('Дата и время')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        verbose_name='Пользователь',
    )
    object_type = models.CharField('Объект (таблица)', max_length=64)
    object_id = models.BigIntegerField('Идентификатор записи')
    action = models.CharField('Действие', max_length=20)
    changes = models.CharField('Сведения об изменениях', max_length=2000, null=True, blank=True)

    class Meta:
        db_table = 'audit_log'
        verbose_name = 'Запись журнала изменений'
        verbose_name_plural = 'Журнал изменений'

    def __str__(self):
        return f'Запись журнала изменений №{self.pk}'


class BatchTransfer(models.Model):
    act_no = models.CharField('Номер акта', max_length=30, unique=True)
    batch = models.ForeignKey(
        'Batch',
        on_delete=models.PROTECT,
        verbose_name='Партия',
        related_name='transfers',
    )
    quantity = models.DecimalField('Количество', max_digits=12, decimal_places=3)
    from_department = models.ForeignKey(
        'Department',
        on_delete=models.PROTECT,
        verbose_name='Передающее подразделение',
        related_name='outgoing_transfers',
    )
    to_department = models.ForeignKey(
        'Department',
        on_delete=models.PROTECT,
        verbose_name='Подразделение-получатель',
        related_name='incoming_transfers',
    )
    transferred_at = models.DateTimeField('Дата и время передачи')
    transferred_by = models.ForeignKey(
        'Employee',
        on_delete=models.PROTECT,
        verbose_name='Передал',
        related_name='sent_transfers',
    )
    received_by = models.ForeignKey(
        'Employee',
        on_delete=models.PROTECT,
        verbose_name='Принял',
        related_name='received_transfers',
        null=True,
        blank=True,
    )
    received_at = models.DateTimeField('Получение подтверждено', null=True, blank=True)

    class Meta:
        db_table = 'batch_transfer'
        verbose_name = 'Акт передачи партии'
        verbose_name_plural = 'Акты передачи партий'

    def __str__(self):
        return self.act_no
