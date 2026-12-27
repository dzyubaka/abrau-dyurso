from django.urls import path

from . import views

urlpatterns = [
    path('accepted-batches/', views.AcceptedBatchList.as_view(), name='accepted-batch-list'),
    path('tech-cards/', views.TechCardList.as_view(), name='tech-card-list'),
    path('tech-cards/<int:pk>/', views.TechCardDetail.as_view(), name='tech-card-detail'),
    path('operators/', views.OperatorList.as_view(), name='operator-list'),
    path('materials/', views.MaterialList.as_view(), name='material-list'),
    path('processing-cards/', views.ProcessingCardList.as_view(), name='processing-card-list'),
    path('processing-cards/<int:pk>/', views.ProcessingCardDetail.as_view(), name='processing-card-detail'),
    path('equipment/<int:equipment_id>/readiness/', views.EquipmentReadiness.as_view(), name='equipment-readiness'),
    path('processing-cards/<int:pk>/crushing/', views.Crushing.as_view(), name='processing-card-crushing'),
    path(
        'processing-cards/<int:pk>/fermentation/context/',
        views.FermentationContext.as_view(), name='fermentation-context',
    ),
    path(
        'processing-cards/<int:pk>/fermentation/control-plan/',
        views.FermentationControlPlan.as_view(), name='fermentation-control-plan',
    ),
    path('processing-cards/<int:pk>/fermentation/', views.FermentationStart.as_view(), name='fermentation-start'),
    path(
        'processing-cards/<int:pk>/fermentation/materials/',
        views.FermentationMaterialUsage.as_view(), name='fermentation-material-usage',
    ),
    path(
        'processing-cards/<int:pk>/fermentation/nonconformities/',
        views.FermentationNonconformities.as_view(), name='fermentation-nonconformities',
    ),
    path(
        'processing-cards/<int:pk>/fermentation/measurements/',
        views.FermentationMeasurement.as_view(), name='fermentation-measurement',
    ),
    path(
        'processing-cards/<int:pk>/fermentation/journal/',
        views.FermentationJournal.as_view(), name='fermentation-journal',
    ),
    path(
        'processing-cards/<int:pk>/fermentation/finish/',
        views.FermentationFinish.as_view(), name='fermentation-finish',
    ),
    path(
        'processing-cards/<int:pk>/press-authorization/',
        views.PressAuthorization.as_view(), name='press-authorization',
    ),
    path(
        'processing-cards/<int:pk>/pressing/context/',
        views.PressingContext.as_view(), name='pressing-context',
    ),
    path(
        'processing-cards/<int:pk>/pressing/',
        views.Pressing.as_view(), name='pressing',
    ),
    path(
        'processing-cards/<int:pk>/pomace-quality/',
        views.PomaceQuality.as_view(), name='pomace-quality',
    ),
    path(
        'processing-cards/<int:pk>/pomace-transfers/',
        views.PomaceTransferList.as_view(), name='pomace-transfer-list',
    ),
    path(
        'processing-cards/<int:pk>/pomace-transfers/<int:transfer_id>/',
        views.PomaceTransferDetail.as_view(), name='pomace-transfer-detail',
    ),
    path(
        'processing-cards/<int:pk>/pomace-transfers/<int:transfer_id>/confirm/',
        views.PomaceTransferConfirm.as_view(), name='pomace-transfer-confirm',
    ),
    path('pomace-transfers/', views.IncomingPomaceTransferList.as_view(), name='incoming-pomace-transfer-list'),
]
