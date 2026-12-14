from django.contrib import admin

from . import models

admin.site.register([
    models.Indicator,
    models.ControlPoint,
    models.IndicatorNorm,
    models.Nonconformity,
    models.NonconformityBatch,
    models.NCDecision,
    models.CorrectiveAction,
    models.BatchRelease,
    models.SanitationPlan,
    models.Sanitation,
    models.OHSBriefing,
    models.WorkAdmission,
    models.Incident,
    models.IncidentNotice,
])


@admin.register(models.Sample, models.TestReport, models.TestResult, models.Measurement)
class LaboratoryRecordAdmin(admin.ModelAdmin):
    """Запись и подпись проходят через API с проверкой норм и автора."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
