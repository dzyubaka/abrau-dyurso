from django.db.models import Prefetch
from rest_framework import generics

from . import models, serializers


class DepartmentList(generics.ListAPIView):
    required_permissions = {'GET': 'core.view_department'}
    queryset = models.Department.objects.order_by('code')
    serializer_class = serializers.DepartmentSerializer


class EmployeeList(generics.ListAPIView):
    required_permissions = {'GET': 'core.view_employee'}
    queryset = models.Employee.objects.order_by('personnel_no')
    serializer_class = serializers.EmployeeSerializer


class ItemList(generics.ListAPIView):
    required_permissions = {'GET': 'core.view_item'}
    queryset = models.Item.objects.order_by('code')
    serializer_class = serializers.ItemSerializer


class EquipmentList(generics.ListAPIView):
    required_permissions = {'GET': 'core.view_equipment'}
    queryset = models.Equipment.objects.order_by('inventory_no')
    serializer_class = serializers.EquipmentSerializer


class NormativeDocumentList(generics.ListAPIView):
    required_permissions = {'GET': 'core.view_normativedocument'}
    queryset = models.NormativeDocument.objects.order_by('title', 'id')
    serializer_class = serializers.NormativeDocumentSerializer


class BatchViewMixin:
    required_permissions = {'GET': 'core.view_batch'}
    serializer_class = serializers.BatchSerializer
    queryset = models.Batch.objects.order_by('batch_no').prefetch_related(
        Prefetch(
            'incoming_links', models.BatchLink.objects.select_related('source_batch').order_by('id'),
        ),
        Prefetch(
            'outgoing_links', models.BatchLink.objects.select_related('result_batch').order_by('id'),
        ),
    )


class BatchList(BatchViewMixin, generics.ListAPIView):
    def get_queryset(self):
        queryset = super().get_queryset()
        for field in ('batch_no', 'status'):
            if field in self.request.query_params:
                queryset = queryset.filter(**{field: self.request.query_params[field]})
        return queryset


class BatchDetail(BatchViewMixin, generics.RetrieveAPIView):
    pass


class BatchTransferList(generics.ListAPIView):
    required_permissions = {'GET': 'core.view_batchtransfer'}
    queryset = models.BatchTransfer.objects.order_by('act_no')
    serializer_class = serializers.BatchTransferSerializer
