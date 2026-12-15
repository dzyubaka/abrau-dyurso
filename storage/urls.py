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
]
