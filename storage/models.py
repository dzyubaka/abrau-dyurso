from django.db import models


class StorageLocation(models.Model):
    code = models.CharField('Код места', max_length=20, unique=True)
    name = models.CharField('Наименование', max_length=100)
    location_type = models.CharField('Тип', max_length=30)
    department = models.ForeignKey('core.Department', on_delete=models.PROTECT, verbose_name='Склад')
    equipment = models.ForeignKey(
        'core.Equipment',
        on_delete=models.PROTECT,
        verbose_name='Ёмкость (если место — ёмкость)',
        null=True,
        blank=True,
    )
    capacity = models.DecimalField(
        'Вместимость',
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
    )
    capacity_unit = models.CharField('Единица вместимости', max_length=10, null=True, blank=True)
    status = models.CharField('Статус', max_length=20)

    class Meta:
        db_table = 'storage_location'
        verbose_name = 'Место хранения'
        verbose_name_plural = 'Места хранения'

    def __str__(self):
        return f'{self.code} · {self.name}'


class StockOperation(models.Model):
    op_no = models.CharField('Номер операции', max_length=30, unique=True)
    op_type = models.CharField('Вид операции', max_length=20)
    op_at = models.DateTimeField('Дата и время')
    batch = models.ForeignKey('core.Batch', on_delete=models.PROTECT, verbose_name='Партия')
    quantity = models.DecimalField('Количество', max_digits=12, decimal_places=3)
    from_location = models.ForeignKey(
        'StorageLocation',
        on_delete=models.PROTECT,
        verbose_name='Место хранения — откуда',
        related_name='outgoing_operations',
        null=True,
        blank=True,
    )
    to_location = models.ForeignKey(
        'StorageLocation',
        on_delete=models.PROTECT,
        verbose_name='Место хранения — куда',
        related_name='incoming_operations',
        null=True,
        blank=True,
    )
    to_department = models.ForeignKey(
        'core.Department',
        on_delete=models.PROTECT,
        verbose_name='Получатель (при выдаче)',
        null=True,
        blank=True,
    )
    transfer = models.ForeignKey(
        'core.BatchTransfer',
        on_delete=models.PROTECT,
        verbose_name='Акт передачи (при поступлении)',
        null=True,
        blank=True,
    )
    order_ref = models.CharField('Задание на движение партии', max_length=50, null=True, blank=True)
    employee = models.ForeignKey(
        'core.Employee',
        on_delete=models.PROTECT,
        verbose_name='Ответственный сотрудник',
    )

    class Meta:
        db_table = 'stock_operation'
        verbose_name = 'Складская операция'
        verbose_name_plural = 'Складские операции'

    def __str__(self):
        return self.op_no


class StorageCheck(models.Model):
    batch = models.ForeignKey('core.Batch', on_delete=models.PROTECT, verbose_name='Партия')
    check_type = models.CharField('Вид проверки', max_length=20)
    checked_at = models.DateTimeField('Дата и время')
    checked_by = models.ForeignKey('core.Employee', on_delete=models.PROTECT, verbose_name='Технолог')
    test_report = models.ForeignKey(
        'quality.TestReport',
        on_delete=models.PROTECT,
        verbose_name='Протокол испытаний (при допуске)',
        null=True,
        blank=True,
    )
    conditions_ok = models.BooleanField('Условия хранения соблюдены', null=True, blank=True)
    expiry_ok = models.BooleanField('Срок хранения не истёк', null=True, blank=True)
    decision = models.CharField('Решение', max_length=30)
    nonconformity = models.ForeignKey(
        'quality.Nonconformity',
        on_delete=models.PROTECT,
        verbose_name='Несоответствие (передано в П3)',
        null=True,
        blank=True,
    )
    note = models.CharField('Итоги контроля', max_length=500, null=True, blank=True)

    class Meta:
        db_table = 'storage_check'
        verbose_name = 'Проверка партии на складе'
        verbose_name_plural = 'Проверки партий на складе'
        permissions = [('control_storagecheck', 'Контролировать хранение партии')]

    def __str__(self):
        return f'Проверка партии на складе №{self.pk}'
