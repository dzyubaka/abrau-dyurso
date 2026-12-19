import json
from decimal import Decimal

from rest_framework import serializers

from core.models import AuditLog, Batch, BatchLink, BatchTransfer, Department, Item
from quality.models import (
    BatchRelease, ControlPoint, Indicator, IndicatorNorm, Measurement, Nonconformity,
    TestReport,
)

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


class DateRangeSerializer(serializers.Serializer):
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, attrs):
        if (
            attrs.get('date_from') and attrs.get('date_to')
            and attrs['date_from'] > attrs['date_to']
        ):
            raise serializers.ValidationError({
                'date_to': 'Конец периода не может быть раньше начала.',
            })
        return attrs


class StorageNormFilters(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1, required=False)


class StorageMeasurementFilters(DateRangeSerializer):
    pass


class StorageCheckFilters(serializers.Serializer):
    check_type = serializers.ChoiceField(
        choices=('admission', 'storage_control'), required=False,
    )


class StockOperationFilters(DateRangeSerializer):
    op_type = serializers.ChoiceField(
        choices=('receipt', 'placement', 'relocation', 'issue'), required=False,
    )
    batch_id = serializers.IntegerField(min_value=1, required=False)
    location_id = serializers.IntegerField(min_value=1, required=False)


class StorageIndicatorNormSerializer(serializers.ModelSerializer):
    class Meta:
        model = IndicatorNorm
        fields = (
            'indicator_id', 'control_point_id', 'item_id', 'min_value', 'max_value',
            'basis_doc_id',
        )


class StorageIndicatorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Indicator
        fields = ('id', 'code', 'name', 'unit')


class StorageControlPointSerializer(serializers.ModelSerializer):
    class Meta:
        model = ControlPoint
        fields = ('id', 'code', 'name')


class StorageNormEntrySerializer(serializers.ModelSerializer):
    indicator_norm = serializers.SerializerMethodField()
    indicator = serializers.SerializerMethodField()
    control_point = serializers.SerializerMethodField()

    class Meta:
        model = IndicatorNorm
        fields = ('indicator_norm', 'indicator', 'control_point')

    def get_indicator_norm(self, obj):
        return StorageIndicatorNormSerializer(obj).data

    def get_indicator(self, obj):
        return StorageIndicatorSerializer(obj.indicator).data

    def get_control_point(self, obj):
        return StorageControlPointSerializer(obj.control_point).data


class StorageMeasurementSerializer(serializers.ModelSerializer):
    location_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Measurement
        fields = (
            'id', 'indicator_id', 'measured_at', 'value_num', 'location_id',
            'measured_by_id', 'is_compliant', 'note',
        )


class StorageNonconformitySerializer(serializers.ModelSerializer):
    batch_ids = serializers.SlugRelatedField(
        source='nonconformitybatch_set', slug_field='batch_id', many=True, read_only=True,
    )

    class Meta:
        model = Nonconformity
        fields = (
            'id', 'batch_ids', 'nc_no', 'detected_at', 'detected_by_id', 'source', 'measurement_id',
            'description', 'status',
        )


class BatchReleaseBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = BatchRelease
        fields = ('id', 'batch_id', 'decision', 'decided_at')


class StorageMeasurementCreateSerializer(serializers.Serializer):
    indicator_id = related_id('indicator', Indicator.objects.all(), write_only=True)
    control_point_id = related_id(
        'control_point', ControlPoint.objects.all(), write_only=True,
    )
    measured_at = serializers.DateTimeField()
    value_num = serializers.DecimalField(max_digits=12, decimal_places=4)
    note = serializers.CharField(
        max_length=500, required=False, allow_null=True, allow_blank=True,
    )


class StorageCheckCreateSerializer(serializers.Serializer):
    checked_at = serializers.DateTimeField()
    decision = serializers.ChoiceField(choices=('fit', 'hold', 'unfit'))
    note = serializers.CharField(
        max_length=500, required=False, allow_null=True, allow_blank=True,
    )


class RelocationCreateSerializer(serializers.Serializer):
    order_ref = serializers.CharField(max_length=50)
    from_location_id = related_id(
        'from_location', models.StorageLocation.objects.all(), write_only=True,
    )
    to_location_id = related_id(
        'to_location', models.StorageLocation.objects.all(), write_only=True,
    )
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal('0.001'),
    )
    op_at = serializers.DateTimeField()


class IssueCreateSerializer(serializers.Serializer):
    order_ref = serializers.CharField(max_length=50)
    from_location_id = related_id(
        'from_location', models.StorageLocation.objects.all(), write_only=True,
    )
    to_department_id = related_id(
        'to_department', Department.objects.all(), write_only=True,
    )
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal('0.001'),
    )
    op_at = serializers.DateTimeField()


class AuditLogSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(read_only=True)
    changes = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = (
            'id', 'logged_at', 'user_id', 'object_type', 'object_id', 'action', 'changes',
        )

    def get_changes(self, obj):
        try:
            changes = json.loads(obj.changes) if obj.changes else {}
        except (TypeError, ValueError):
            return obj.changes
        if isinstance(changes, dict):
            return {
                key: value for key, value in changes.items()
                if key not in ('key', 'fingerprint')
            }
        return changes
