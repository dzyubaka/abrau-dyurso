from django.urls import path

from . import views

urlpatterns = [
    path('maintenance-norms/', views.MaintenanceNormListCreate.as_view(), name='maintenance-norm-list-create'),
    path('pm-schedules/', views.PMScheduleListCreate.as_view(), name='pm-schedule-list-create'),
    path('pm-schedules/<int:pk>/', views.PMScheduleDetail.as_view(), name='pm-schedule-detail'),
    path('pm-schedules/<int:pk>/items/', views.PMScheduleItems.as_view(), name='pm-schedule-items'),
    path('pm-schedules/<int:pk>/approve/', views.PMScheduleApprove.as_view(), name='pm-schedule-approve'),
    path('repair-requests/', views.RepairRequestCreate.as_view(), name='repair-request-create'),
    path('maintenance-works/', views.MaintenanceWorkCreate.as_view(), name='maintenance-work-create'),
    path('maintenance-works/<int:pk>/', views.MaintenanceWorkDetail.as_view(), name='maintenance-work-detail'),
    path('maintenance-works/<int:pk>/complete/', views.CompleteMaintenanceWork.as_view(), name='maintenance-work-complete'),
    path('maintenance-works/<int:pk>/calibration-reports/', views.CalibrationReportCreate.as_view(), name='calibration-report-create'),
    path('maintenance-works/<int:pk>/acceptance/', views.WorkAcceptance.as_view(), name='maintenance-work-acceptance'),
    path('downtime/', views.DowntimeListCreate.as_view(), name='downtime-list-create'),
    path('downtime/<int:pk>/', views.DowntimeClose.as_view(), name='downtime-close'),
    path('equipment/<int:equipment_id>/maintenance-history/', views.EquipmentMaintenanceHistory.as_view(), name='equipment-maintenance-history'),
]
