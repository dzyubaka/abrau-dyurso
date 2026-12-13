from django.contrib import admin

from . import models

admin.site.register([
    models.Department,
    models.Item,
    models.BatchLink,
    models.NormativeDocument,
    models.Approval,
])


@admin.register(models.Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ('personnel_no', 'full_name', 'department', 'position', 'user', 'is_active')
    search_fields = ('personnel_no', 'full_name', 'user__username')
    list_filter = ('department', 'is_active')


@admin.register(models.Equipment)
class EquipmentAdmin(admin.ModelAdmin):
    list_display = ('inventory_no', 'name', 'department', 'status')
    search_fields = ('inventory_no', 'name')


@admin.register(models.Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ('batch_no', 'item', 'quantity', 'department', 'status')
    search_fields = ('batch_no',)
    list_filter = ('status',)


@admin.register(models.BatchTransfer)
class BatchTransferAdmin(admin.ModelAdmin):
    list_display = ('act_no', 'batch', 'from_department', 'to_department', 'received_at')
    search_fields = ('act_no', 'batch__batch_no')


@admin.register(models.AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('logged_at', 'user', 'object_type', 'object_id', 'action')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
