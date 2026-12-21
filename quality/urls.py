from django.urls import path

from . import views

urlpatterns = [
    path('sanitation-plans/', views.SanitationPlanList.as_view(), name='sanitation-plan-list'),
    path('sanitations/', views.SanitationList.as_view(), name='sanitation-list'),
    path('sanitations/<int:pk>/check/', views.SanitationCheck.as_view(), name='sanitation-check'),
    path('control-points/', views.ControlPointList.as_view(), name='control-point-list'),
    path('indicators/', views.IndicatorList.as_view(), name='indicator-list'),
    path('indicator-norms/', views.IndicatorNormList.as_view(), name='indicator-norm-list'),
    path('measurements/', views.MeasurementList.as_view(), name='measurement-list'),
    path('samples/', views.SampleList.as_view(), name='sample-list'),
    path('samples/<int:pk>/', views.SampleDetail.as_view(), name='sample-detail'),
    path('test-reports/', views.TestReportList.as_view(), name='test-report-list'),
    path('test-reports/<int:pk>/', views.TestReportDetail.as_view(), name='test-report-detail'),
    path('test-reports/<int:pk>/results/', views.TestResultCreate.as_view(), name='test-result-create'),
    path('test-reports/<int:pk>/sign/', views.SignTestReport.as_view(), name='test-report-sign'),
    path('nonconformities/', views.NonconformityList.as_view(), name='nonconformity-list'),
    path('nonconformities/<int:pk>/close/', views.CloseNonconformity.as_view(), name='nonconformity-close'),
    path('batch-releases/', views.BatchReleaseCreate.as_view(), name='batch-release-create'),
    path('batches/<int:pk>/release-check/', views.ReleaseCheck.as_view(), name='release-check'),
    path('batches/<int:pk>/release-decision/', views.ReleaseDecision.as_view(), name='release-decision'),
]
