from django.urls import path

from . import views

urlpatterns = [
    path('incoming-transfers/', views.IncomingTransferList.as_view(), name='incoming-transfer-list'),
    path('incoming-transfers/<int:pk>/', views.IncomingTransferDetail.as_view(), name='incoming-transfer-detail'),
    path('incoming-transfers/<int:pk>/receive/', views.ReceiveTransfer.as_view(), name='incoming-transfer-receive'),
    path('batches/<int:pk>/admission-checks/', views.AdmissionCheckCreate.as_view(), name='admission-check-create'),
    path('batches/<int:pk>/receipt/', views.ReceiptCreate.as_view(), name='batch-receipt-create'),
    path('batches/<int:pk>/placements/', views.PlacementCreate.as_view(), name='batch-placement-create'),
    path('storage-locations/', views.StorageLocationList.as_view(), name='storage-location-list'),
    path('storage-locations/<int:pk>/', views.StorageLocationDetail.as_view(), name='storage-location-detail'),
    path('storage-norms/', views.StorageNormList.as_view(), name='storage-norm-list'),
    path(
        'storage-locations/<int:location_id>/measurements/',
        views.StorageMeasurementCollection.as_view(),
        name='storage-measurement-collection',
    ),
    path(
        'batches/<int:batch_id>/storage-checks/',
        views.BatchStorageCheckCollection.as_view(),
        name='batch-storage-check-collection',
    ),
    path(
        'batches/<int:batch_id>/movement-readiness/',
        views.BatchMovementReadiness.as_view(),
        name='batch-movement-readiness',
    ),
    path(
        'batches/<int:batch_id>/relocations/',
        views.RelocationCreate.as_view(),
        name='batch-relocation-create',
    ),
    path(
        'batches/<int:batch_id>/issues/',
        views.IssueCreate.as_view(),
        name='batch-issue-create',
    ),
    path('stock-operations/', views.StockOperationList.as_view(), name='stock-operation-list'),
    path(
        'stock-operations/<int:operation_id>/',
        views.StockOperationDetail.as_view(),
        name='stock-operation-detail',
    ),
]
