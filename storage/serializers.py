from decimal import Decimal

from rest_framework import serializers

from core.models import Batch, BatchLink, BatchTransfer, Item
from quality.models import TestReport

from . import models


def related_id(source, queryset, *, write_only=False):
    return serializers.PrimaryKeyRelatedField(
        source=source, queryset=queryset, pk_field=serializers.IntegerField(min_value=1),
        write_only=write_only,
    )


class BatchTransferSerializer(serializers.ModelSerializer):
    class Meta:
        model = BatchTransfer
        fields = (
            'id', 'act_no', 'batch_id', 'quantity', 'from_department_id', 'to_department_id',
            'transferred_at', 'transferred_by_id', 'received_by_id', 'received_at',
        )


class BatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Batch
        fields = (
            'id', 'batch_no', 'item_id', 'quantity', 'created_at', 'expiry_date',
            'department_id', 'status',
        )


class ItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = Item
        fields = ('id', 'code', 'name', 'item_type', 'unit', 'shelf_life_days')


class BatchLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = BatchLink
        fields = ('source_batch_id', 'result_batch_id')


class IncomingTransferDetailsSerializer(serializers.ModelSerializer):
    batch_transfer = serializers.SerializerMethodField()
    batch = serializers.SerializerMethodField()
    item = serializers.SerializerMethodField()
    batch_links = serializers.SerializerMethodField()

    class Meta:
        model = BatchTransfer
        fields = ('batch_transfer', 'batch', 'item', 'batch_links')

    def get_batch_transfer(self, obj):
        return BatchTransferSerializer(obj).data

    def get_batch(self, obj):
        return BatchSerializer(obj.batch).data

    def get_item(self, obj):
        return ItemSerializer(obj.batch.item).data

    def get_batch_links(self, obj):
        links = BatchLink.objects.filter(result_batch=obj.batch).order_by('id')
        return BatchLinkSerializer(links, many=True).data


class IncomingTransferFilters(serializers.Serializer):
    received = serializers.BooleanField(required=False)
    item_id = serializers.IntegerField(min_value=1, required=False)


class StorageLocationFilters(serializers.Serializer):
    status = serializers.ChoiceField(choices=('free', 'occupied'), required=False)
    department_id = serializers.IntegerField(min_value=1, required=False)
    location_type = serializers.CharField(max_length=30, required=False)


class StorageLocationSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.StorageLocation
        fields = (
            'id', 'code', 'name', 'location_type', 'department_id', 'equipment_id',
            'capacity', 'capacity_unit', 'status',
        )


class BalanceSerializer(serializers.Serializer):
    batch_id = serializers.IntegerField()
    location_id = serializers.IntegerField()
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3)


class StorageCheckSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.StorageCheck
        fields = (
            'id', 'batch_id', 'check_type', 'checked_at', 'checked_by_id', 'test_report_id',
            'conditions_ok', 'expiry_ok', 'decision', 'nonconformity_id', 'note',
        )


class StockOperationSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.StockOperation
        fields = (
            'id', 'op_no', 'op_type', 'op_at', 'batch_id', 'quantity', 'from_location_id',
            'to_location_id', 'to_department_id', 'transfer_id', 'order_ref', 'employee_id',
        )


class TransferReceiveSerializer(serializers.Serializer):
    received_at = serializers.DateTimeField()


class AdmissionCheckSerializer(serializers.Serializer):
    test_report_id = serializers.PrimaryKeyRelatedField(
        source='test_report', queryset=TestReport.objects.all(),
        pk_field=serializers.IntegerField(min_value=1),
        required=False, allow_null=True, write_only=True,
    )
    checked_at = serializers.DateTimeField()
    decision = serializers.ChoiceField(choices=('admitted', 'rejected'))
    note = serializers.CharField(max_length=500, required=False, allow_null=True, allow_blank=True)

    def to_representation(self, instance):
        return {
            'storage_check': StorageCheckSerializer(instance).data,
            'batch': BatchSerializer(instance.batch).data,
        }


class ReceiptSerializer(serializers.Serializer):
    transfer_id = related_id('transfer', BatchTransfer.objects.all(), write_only=True)
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal('0.001'),
    )
    op_at = serializers.DateTimeField()

    def to_representation(self, instance):
        return {
            'stock_operation': StockOperationSerializer(instance).data,
            'batch': BatchSerializer(instance.batch).data,
            'item': ItemSerializer(instance.batch.item).data,
        }


class PlacementSerializer(serializers.Serializer):
    to_location_id = related_id('to_location', models.StorageLocation.objects.all(), write_only=True)
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal('0.001'),
    )
    op_at = serializers.DateTimeField()

    def to_representation(self, instance):
        return {
            'stock_operation': StockOperationSerializer(instance).data,
            'storage_location': StorageLocationSerializer(instance.to_location).data,
            'batch': BatchSerializer(instance.batch).data,
        }
