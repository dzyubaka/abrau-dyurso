from django.db.models import Prefetch
from rest_framework import generics

from . import models, serializers


def _pomace_recipient_scope(user):
    is_recipient = user.groups.filter(
        name__in=('Получатель выжимки', 'П1 · Получатель выжимки'),
    ).exists()
    if not is_recipient:
        return False, None
    employee = getattr(user, 'employee', None)
    if employee is None or not employee.is_active:
        return True, None
    return True, employee.department_id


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

    def get_queryset(self):
        queryset = super().get_queryset()
        is_recipient, department_id = _pomace_recipient_scope(self.request.user)
        if is_recipient:
            if department_id is None:
                return queryset.none()
            assigned_batches = models.BatchTransfer.objects.filter(
                to_department_id=department_id,
                batch__incoming_links__operation__operation_type='pressing',
            ).values('batch_id')
            queryset = queryset.filter(pk__in=assigned_batches)
        return queryset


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

    def get_queryset(self):
        queryset = super().get_queryset()
        is_recipient, department_id = _pomace_recipient_scope(self.request.user)
        if is_recipient:
            if department_id is None:
                return queryset.none()
            queryset = queryset.filter(
                to_department_id=department_id,
                batch__incoming_links__operation__operation_type='pressing',
            ).distinct()
        return queryset
