from django.contrib import admin

from . import models

admin.site.register([
    models.Indicator,
    models.ControlPoint,
    models.IndicatorNorm,
    models.Sample,
    models.TestReport,
    models.TestResult,
    models.Measurement,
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
