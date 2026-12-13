from django.urls import path

from . import views

urlpatterns = [
    path('departments/', views.DepartmentList.as_view(), name='department-list'),
    path('employees/', views.EmployeeList.as_view(), name='employee-list'),
    path('items/', views.ItemList.as_view(), name='item-list'),
    path('equipment/', views.EquipmentList.as_view(), name='equipment-list'),
    path('normative-docs/', views.NormativeDocumentList.as_view(), name='normative-document-list'),
    path('batches/', views.BatchList.as_view(), name='batch-list'),
    path('batches/<int:pk>/', views.BatchDetail.as_view(), name='batch-detail'),
    path('batch-transfers/', views.BatchTransferList.as_view(), name='batch-transfer-list'),
]
