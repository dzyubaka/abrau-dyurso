import hashlib
import json

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.serializers import UUIDField

from core.models import Batch, BatchTransfer
from quality.models import ControlPoint, IndicatorNorm, Measurement

from . import models, operations, serializers


def current_employee(request):
    employee = getattr(request.user, 'employee', None)
    if not employee or not employee.is_active:
        raise PermissionDenied()
    return employee


def request_idempotency(request):
    key = request.headers.get('Idempotency-Key')
    if key is None:
        return None, None
    parsed = UUIDField().run_validation(key)
    payload = json.dumps({'path': request.path, 'body': request.data}, sort_keys=True).encode()
    return parsed, hashlib.sha256(payload).hexdigest()


class IncomingTransferList(generics.ListAPIView):
    required_permissions = {'GET': 'core.view_batchtransfer'}
    serializer_class = serializers.IncomingTransferDetailsSerializer

    def get_queryset(self):
        filters = serializers.IncomingTransferFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        queryset = BatchTransfer.objects.select_related('batch__item').order_by('-transferred_at', '-id')
        received = filters.validated_data.get('received')
        if received is True:
            queryset = queryset.filter(received_at__isnull=False)
        elif received is False:
            queryset = queryset.filter(received_at__isnull=True)
        if 'item_id' in filters.validated_data:
            queryset = queryset.filter(batch__item_id=filters.validated_data['item_id'])
        return queryset


class IncomingTransferDetail(generics.RetrieveAPIView):
    required_permissions = {'GET': 'core.view_batchtransfer'}
    serializer_class = serializers.IncomingTransferDetailsSerializer
    queryset = BatchTransfer.objects.select_related('batch__item')


class ReceiveTransfer(generics.GenericAPIView):
    required_permissions = {'POST': 'core.change_batchtransfer'}
    serializer_class = serializers.TransferReceiveSerializer

    def post(self, request, pk):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key, fingerprint = request_idempotency(request)
        transfer = operations.receive_transfer(
            transfer_id=pk, employee=current_employee(request), key=key, fingerprint=fingerprint,
            **serializer.validated_data,
        )
        return Response(serializers.IncomingTransferDetailsSerializer(transfer).data)


class AdmissionCheckCreate(generics.GenericAPIView):
    required_permissions = {'POST': 'storage.add_storagecheck'}
    serializer_class = serializers.AdmissionCheckSerializer

    def post(self, request, pk):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key, fingerprint = request_idempotency(request)
        check = operations.register_admission_check(
            batch_id=pk, employee=current_employee(request), key=key, fingerprint=fingerprint,
            **serializer.validated_data,
        )
        return Response(serializers.AdmissionCheckSerializer(check).data, status=201)


class ReceiptCreate(generics.GenericAPIView):
    required_permissions = {'POST': 'storage.add_stockoperation'}
    serializer_class = serializers.ReceiptSerializer

    def post(self, request, pk):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key, fingerprint = request_idempotency(request)
        operation = operations.register_receipt(
            batch_id=pk, employee=current_employee(request), key=key, fingerprint=fingerprint,
            **serializer.validated_data,
        )
        return Response(serializers.ReceiptSerializer(operation).data, status=201)


class PlacementCreate(generics.GenericAPIView):
    required_permissions = {'POST': 'storage.add_stockoperation'}
    serializer_class = serializers.PlacementSerializer

    def post(self, request, pk):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key, fingerprint = request_idempotency(request)
        operation = operations.place_batch(
            batch_id=pk, employee=current_employee(request), key=key, fingerprint=fingerprint,
            **serializer.validated_data,
        )
        return Response(serializers.PlacementSerializer(operation).data, status=201)


class StorageLocationList(generics.ListAPIView):
    required_permissions = {'GET': 'storage.view_storagelocation'}
    serializer_class = serializers.StorageLocationSerializer

    def get_queryset(self):
        filters = serializers.StorageLocationFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return models.StorageLocation.objects.filter(**filters.validated_data).order_by('code', 'id')


class StorageLocationDetail(generics.RetrieveAPIView):
    required_permissions = {'GET': 'storage.view_storagelocation'}
    serializer_class = serializers.StorageLocationSerializer
    queryset = models.StorageLocation.objects.all()

    def retrieve(self, request, *args, **kwargs):
        location = self.get_object()
        balances = operations.location_balance_rows(location.pk)
        batch_ids = sorted(balances)
        batches = Batch.objects.filter(pk__in=batch_ids).order_by('id')
        return Response({
            'storage_location': serializers.StorageLocationSerializer(location).data,
            'balances': [
                serializers.BalanceSerializer({
                    'batch_id': batch_id,
                    'location_id': location.pk,
                    'quantity': balances[batch_id],
                }).data
                for batch_id in batch_ids
            ],
            'batches': serializers.BatchSerializer(batches, many=True).data,
        })


def storage_control_point_ids():
    ids = []
    for point in ControlPoint.objects.all():
        text = f'{point.code} {point.name} {point.process_code or ""}'.casefold()
        process = (point.process_code or '').casefold()
        if (
            'storage' in text or 'хранен' in text or 'склад' in text
            or process.startswith('2.5') or process in ('p5', '5')
        ):
            ids.append(point.pk)
    return ids


def operation_result(operation):
    locations = []
    if operation.from_location_id:
        locations.append(operation.from_location)
    if operation.to_location_id:
        locations.append(operation.to_location)
    audit = operations.latest_operation_audit(operation.pk)
    return {
        'stock_operation': serializers.StockOperationSerializer(operation).data,
        'batch': serializers.BatchSerializer(operation.batch).data,
        'storage_locations': serializers.StorageLocationSerializer(
            locations, many=True,
        ).data,
        'audit_log': serializers.AuditLogSerializer(audit).data if audit else None,
    }


class StorageNormList(generics.ListAPIView):
    required_permissions = {'GET': 'storage.view_storagelocation'}
    serializer_class = serializers.StorageNormEntrySerializer

    def get_queryset(self):
        filters = serializers.StorageNormFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        queryset = IndicatorNorm.objects.select_related('indicator', 'control_point').filter(
            control_point_id__in=storage_control_point_ids(), item__isnull=False,
        )
        if 'item_id' in filters.validated_data:
            queryset = queryset.filter(item_id=filters.validated_data['item_id'])
        return queryset.order_by('control_point__code', 'indicator__code', 'id')


class StorageMeasurementCollection(generics.GenericAPIView):
    required_permissions = {
        'GET': 'storage.view_storagelocation',
        'POST': 'storage.add_stockoperation',
    }
    serializer_class = serializers.StorageMeasurementCreateSerializer

    def get(self, request, location_id):
        location = get_object_or_404(models.StorageLocation, pk=location_id)
        filters = serializers.StorageMeasurementFilters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        queryset = Measurement.objects.select_related('indicator').filter(
            location=location,
        ).order_by('measured_at', 'id')
        queryset = operations.filter_by_date_range(
            queryset, 'measured_at', **filters.validated_data,
        )
        return Response(serializers.StorageMeasurementSerializer(queryset, many=True).data)

    def post(self, request, location_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        location = get_object_or_404(models.StorageLocation, pk=location_id)
        key, fingerprint = request_idempotency(request)
        measurement, nonconformity = operations.record_storage_measurement(
            location=location, employee=current_employee(request), key=key,
            fingerprint=fingerprint, **serializer.validated_data,
        )
        return Response({
            'measurement': serializers.StorageMeasurementSerializer(measurement).data,
            'nonconformity': (
                serializers.StorageNonconformitySerializer(nonconformity).data
                if nonconformity else None
            ),
        }, status=201)


class BatchStorageCheckCollection(generics.GenericAPIView):
    required_permissions = {
        'GET': 'storage.view_storagecheck',
        'POST': 'storage.control_storagecheck',
    }
    serializer_class = serializers.StorageCheckCreateSerializer

    def get(self, request, batch_id):
        batch = get_object_or_404(Batch, pk=batch_id)
        filters = serializers.StorageCheckFilters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        queryset = models.StorageCheck.objects.filter(
            batch=batch, **filters.validated_data,
        ).order_by('checked_at', 'id')
        return Response(serializers.StorageCheckSerializer(queryset, many=True).data)

    def post(self, request, batch_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key, fingerprint = request_idempotency(request)
        check = operations.register_storage_control(
            batch_id=batch_id, employee=current_employee(request), key=key,
            fingerprint=fingerprint, **serializer.validated_data,
        )
        return Response({
            'storage_check': serializers.StorageCheckSerializer(check).data,
            'batch': serializers.BatchSerializer(check.batch).data,
            'nonconformity': (
                serializers.StorageNonconformitySerializer(check.nonconformity).data
                if check.nonconformity_id else None
            ),
        }, status=201)


class BatchMovementReadiness(generics.GenericAPIView):
    required_permissions = {'GET': 'storage.view_storagelocation'}

    def get(self, request, batch_id):
        batch = get_object_or_404(Batch.objects.select_related('item'), pk=batch_id)
        state = operations.movement_readiness(batch)
        balances = operations.batch_balance_rows(batch.pk)
        return Response({
            'batch': serializers.BatchSerializer(batch).data,
            'last_storage_check': (
                serializers.StorageCheckSerializer(state['last_storage_check']).data
                if state['last_storage_check'] else None
            ),
            'batch_release': (
                serializers.BatchReleaseBriefSerializer(state['batch_release']).data
                if state['batch_release'] else None
            ),
            'balances': [
                serializers.BalanceSerializer({
                    'batch_id': batch.pk, 'location_id': location_id, 'quantity': quantity,
                }).data
                for location_id, quantity in sorted(balances.items())
            ],
            'allowed_operations': state['allowed_operations'],
            'reasons': state['reasons'],
        })


class RelocationCreate(generics.GenericAPIView):
    required_permissions = {'POST': 'storage.add_stockoperation'}
    serializer_class = serializers.RelocationCreateSerializer

    def post(self, request, batch_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key, fingerprint = request_idempotency(request)
        operation = operations.relocate_batch(
            batch_id=batch_id, employee=current_employee(request), key=key,
            fingerprint=fingerprint, **serializer.validated_data,
        )
        return Response(operation_result(operation), status=201)


class IssueCreate(generics.GenericAPIView):
    required_permissions = {'POST': 'storage.add_stockoperation'}
    serializer_class = serializers.IssueCreateSerializer

    def post(self, request, batch_id):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key, fingerprint = request_idempotency(request)
        operation = operations.issue_batch(
            batch_id=batch_id, employee=current_employee(request), key=key,
            fingerprint=fingerprint, **serializer.validated_data,
        )
        return Response(operation_result(operation), status=201)


class StockOperationList(generics.ListAPIView):
    required_permissions = {'GET': 'storage.view_stockoperation'}
    serializer_class = serializers.StockOperationSerializer

    def get_queryset(self):
        filters = serializers.StockOperationFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        data = dict(filters.validated_data)
        date_from = data.pop('date_from', None)
        date_to = data.pop('date_to', None)
        location_id = data.pop('location_id', None)
        queryset = models.StockOperation.objects.filter(**data)
        if location_id:
            queryset = queryset.filter(
                Q(from_location_id=location_id) | Q(to_location_id=location_id),
            )
        queryset = operations.filter_by_date_range(
            queryset, 'op_at', date_from, date_to,
        )
        return queryset.order_by('op_at', 'id')


class StockOperationDetail(generics.GenericAPIView):
    required_permissions = {'GET': 'storage.view_stockoperation'}

    def get(self, request, operation_id):
        operation = get_object_or_404(models.StockOperation, pk=operation_id)
        audit_logs = operations.operation_audit_logs(operation.pk)
        return Response({
            'stock_operation': serializers.StockOperationSerializer(operation).data,
            'audit_log': serializers.AuditLogSerializer(audit_logs, many=True).data,
        })
