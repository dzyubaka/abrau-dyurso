from django.contrib import admin

from . import models

admin.site.register([
    models.MaintenanceNorm,
    models.PMSchedule,
    models.PMScheduleItem,
    models.RepairRequest,
    models.MaintenanceWork,
    models.CalibrationReport,
    models.Downtime,
])
