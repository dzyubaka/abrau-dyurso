from rest_framework import serializers

from core.models import Batch, BatchLink, Department, Employee, Equipment, Item
from core.serializers import (
    BatchSerializer, EmployeeSerializer, EquipmentSerializer, ItemSerializer,
    BatchTransferSerializer, NormativeDocumentSerializer,
)
from quality import models as quality_models, serializers as quality_serializers

from . import models, operations


def related_id(source, queryset, *, required=True):
    return serializers.PrimaryKeyRelatedField(
        source=source, queryset=queryset,
        pk_field=serializers.IntegerField(min_value=1), required=required,
    )


class TechCardSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.TechCard
        fields = (
            'id', 'doc_id', 'route', 'item_id', 'destemming',
            'ferm_temp_min', 'ferm_temp_max', 'ferm_days_plan', 'press_criteria',
        )


class TechCardMaterialSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.TechCardMaterial
        fields = ('id', 'item_id', 'rate', 'stage')


class TechCardDetailsSerializer(serializers.Serializer):
    tech_card = TechCardSerializer()
    materials = TechCardMaterialSerializer(many=True)
    normative_doc = NormativeDocumentSerializer(source='doc')


class ProcessingCardSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.ProcessingCard
        fields = (
            'id', 'card_no', 'grape_batch_id', 'tech_card_id', 'tank_id',
            'technologist_id', 'operator_id', 'created_at', 'status',
            'press_allowed_at', 'press_allowed_by_id',
        )
        read_only_fields = fields


class ProcessOperationSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.ProcessOperation
        fields = (
            'id', 'card_id', 'operation_type', 'equipment_id', 'started_at',
            'finished_at', 'operator_id', 'act_no',
        )
        read_only_fields = fields


class MaterialUsageSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.MaterialUsage
        fields = ('id', 'operation_id', 'item_id', 'material_batch_id', 'quantity')
        read_only_fields = fields


class AcceptedBatchSerializer(serializers.Serializer):
    batch = BatchSerializer()
    item = ItemSerializer()
    test_reports = quality_serializers.TestReportSerializer(many=True)


class MaterialBatchSerializer(serializers.Serializer):
    batch = BatchSerializer()
    item = ItemSerializer()
    available_quantity = serializers.DecimalField(max_digits=12, decimal_places=3)


class ProcessingCardCreateSerializer(serializers.Serializer):
    grape_batch_id = related_id('grape_batch', Batch.objects.all())
    tech_card_id = related_id('tech_card', models.TechCard.objects.select_related('doc'))
    tank_id = related_id('tank', Equipment.objects.all())
    operator_id = related_id('operator', Employee.objects.filter(is_active=True, user__is_active=True))

    def create(self, validated_data):
        return operations.create_processing_card(
            employee=self.context['employee'], key=self.context['key'],
            fingerprint=self.context['fingerprint'], **validated_data,
        )


class CrushingCreateSerializer(serializers.Serializer):
    equipment_id = related_id('equipment', Equipment.objects.all())
    started_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField()
    mash_item_id = related_id('mash_item', Item.objects.filter(is_active=True))
    mash_quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0)

    def validate_mash_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError('Количество должно быть больше нуля.')
        return value

    def create(self, validated_data):
        return operations.register_crushing(
            card_id=self.context['card_id'], employee=self.context['employee'],
            key=self.context['key'], fingerprint=self.context['fingerprint'], **validated_data,
        )


class MaterialUsageInputSerializer(serializers.Serializer):
    item_id = related_id('item', Item.objects.filter(is_active=True))
    material_batch_id = related_id('material_batch', Batch.objects.all())
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0)

    def validate_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError('Количество должно быть больше нуля.')
        return value


class FermentationStartSerializer(serializers.Serializer):
    mash_batch_id = related_id('mash_batch', Batch.objects.all())
    started_at = serializers.DateTimeField()
    materials = MaterialUsageInputSerializer(many=True, allow_empty=True)

    def create(self, validated_data):
        return operations.start_fermentation(
            card_id=self.context['card_id'], employee=self.context['employee'],
            key=self.context['key'], fingerprint=self.context['fingerprint'], **validated_data,
        )


class MaterialUsageCreateSerializer(MaterialUsageInputSerializer):
    def create(self, validated_data):
        return operations.register_material_usage(
            card_id=self.context['card_id'], employee=self.context['employee'],
            key=self.context['key'], fingerprint=self.context['fingerprint'], **validated_data,
        )


class FermentationMeasurementCreateSerializer(serializers.Serializer):
    indicator_id = related_id('indicator', quality_models.Indicator.objects.all())
    control_point_id = related_id('control_point', quality_models.ControlPoint.objects.all())
    measured_at = serializers.DateTimeField()
    value_num = serializers.DecimalField(max_digits=12, decimal_places=4)

    def create(self, validated_data):
        return operations.register_fermentation_measurement(
            card_id=self.context['card_id'], employee=self.context['employee'],
            key=self.context['key'], fingerprint=self.context['fingerprint'], **validated_data,
        )


class FermentationFinishSerializer(serializers.Serializer):
    finished_at = serializers.DateTimeField()

    def create(self, validated_data):
        return operations.finish_fermentation(
            card_id=self.context['card_id'], employee=self.context['employee'],
            key=self.context['key'], fingerprint=self.context['fingerprint'], **validated_data,
        )


class ControlPlanEntrySerializer(serializers.Serializer):
    control_point = quality_serializers.ControlPointSerializer()
    indicator = quality_serializers.IndicatorSerializer()
    indicator_norm = quality_serializers.IndicatorNormSerializer()


class PressContextTestReportHeaderSerializer(serializers.ModelSerializer):
    class Meta:
        model = quality_models.TestReport
        fields = ('id', 'report_no', 'sample_id', 'report_type', 'tested_on', 'tester_id', 'conclusion')


class PressContextTestResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = quality_models.TestResult
        fields = ('report_id', 'indicator_id', 'value_num', 'min_value', 'max_value', 'is_compliant')


class PressContextTestReportSerializer(serializers.Serializer):
    test_report = PressContextTestReportHeaderSerializer()
    test_results = PressContextTestResultSerializer(many=True)


class PressContextSerializer(serializers.Serializer):
    processing_card = ProcessingCardSerializer()
    batch = BatchSerializer()
    measurements = quality_serializers.MeasurementSerializer(many=True)
    test_reports = PressContextTestReportSerializer(many=True)


class PressingCreateSerializer(serializers.Serializer):
    equipment_id = related_id('equipment', Equipment.objects.all())
    started_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField()
    wine_item_id = related_id('wine_item', Item.objects.filter(is_active=True))
    wine_quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0)
    wine_equipment_id = related_id('wine_equipment', Equipment.objects.all())
    pomace_item_id = related_id('pomace_item', Item.objects.filter(is_active=True))
    pomace_quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0)

    def validate_wine_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError('Количество должно быть больше нуля.')
        return value

    def validate_pomace_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError('Количество должно быть больше нуля.')
        return value

    def create(self, validated_data):
        return operations.register_pressing(
            card_id=self.context['card_id'], employee=self.context['employee'],
            key=self.context['key'], fingerprint=self.context['fingerprint'], **validated_data,
        )


class PomaceTransferCreateSerializer(serializers.Serializer):
    batch_id = related_id('batch', Batch.objects.all())
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0)
    from_department_id = related_id('from_department', Department.objects.all())
    to_department_id = related_id('to_department', Department.objects.all())
    transferred_at = serializers.DateTimeField()

    def validate_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError('Количество должно быть больше нуля.')
        return value

    def create(self, validated_data):
        return operations.create_pomace_transfer(
            card_id=self.context['card_id'], employee=self.context['employee'],
            key=self.context['key'], fingerprint=self.context['fingerprint'], **validated_data,
        )


class PomaceTransferConfirmSerializer(serializers.Serializer):
    received_at = serializers.DateTimeField()

    def create(self, validated_data):
        return operations.confirm_pomace_transfer(
            card_id=self.context['card_id'], transfer_id=self.context['transfer_id'],
            employee=self.context['employee'], key=self.context['key'],
            fingerprint=self.context['fingerprint'], **validated_data,
        )


class BatchLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = BatchLink
        fields = ('id', 'source_batch_id', 'result_batch_id', 'operation_id', 'quantity')


class PressingResultSerializer(serializers.Serializer):
    process_operation = ProcessOperationSerializer()
    wine_batch = BatchSerializer()
    pomace_batch = BatchSerializer()
    batch_links = BatchLinkSerializer(many=True)
    processing_card = ProcessingCardSerializer()


class PomaceQualitySerializer(serializers.Serializer):
    batch_id = serializers.IntegerField()
    test_reports = PressContextTestReportSerializer(many=True)
    ready = serializers.BooleanField()
    reasons = serializers.ListField(child=serializers.CharField())


class PomaceTransferResultSerializer(serializers.Serializer):
    batch_transfer = BatchTransferSerializer()
    batch = BatchSerializer()
    processing_card = ProcessingCardSerializer()


class PomaceTransferInboxSerializer(serializers.Serializer):
    card_id = serializers.IntegerField()
    batch_transfer = BatchTransferSerializer()
    batch = BatchSerializer()
