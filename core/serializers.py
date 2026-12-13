from rest_framework import serializers

from . import models


class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Department
        fields = ('id', 'code', 'name', 'dept_type', 'parent_id')


class EmployeeSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Employee
        fields = ('id', 'personnel_no', 'full_name', 'position', 'department_id', 'is_active')


class ItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Item
        fields = ('id', 'code', 'name', 'item_type', 'unit', 'shelf_life_days', 'is_active')


class EquipmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Equipment
        fields = (
            'id', 'inventory_no', 'name', 'equipment_type', 'model', 'manufacturer',
            'serial_no', 'commissioned_on', 'department_id', 'capacity', 'capacity_unit',
            'is_measuring', 'calibration_interval_m', 'status',
        )


class NormativeDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.NormativeDocument
        fields = (
            'id', 'doc_type', 'doc_number', 'title', 'version', 'approved_on',
            'approved_by_id', 'status', 'file_ref',
        )


class IncomingLinkSerializer(serializers.Serializer):
    id = serializers.IntegerField(source='source_batch_id')
    batch_no = serializers.CharField(source='source_batch.batch_no')


class OutgoingLinkSerializer(serializers.Serializer):
    id = serializers.IntegerField(source='result_batch_id')
    batch_no = serializers.CharField(source='result_batch.batch_no')


class BatchSerializer(serializers.ModelSerializer):
    incoming_links = IncomingLinkSerializer(many=True, read_only=True)
    outgoing_links = OutgoingLinkSerializer(many=True, read_only=True)

    class Meta:
        model = models.Batch
        fields = (
            'id', 'batch_no', 'item_id', 'quantity', 'harvest_year', 'created_at',
            'equipment_id', 'department_id', 'expiry_date', 'status',
            'incoming_links', 'outgoing_links',
        )


class BatchTransferSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.BatchTransfer
        fields = (
            'id', 'act_no', 'batch_id', 'quantity', 'from_department_id', 'to_department_id',
            'transferred_at', 'transferred_by_id', 'received_by_id', 'received_at',
        )
