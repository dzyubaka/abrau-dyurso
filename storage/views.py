import hashlib
import json

from rest_framework import generics
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.serializers import UUIDField

from core.models import Batch, BatchTransfer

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
