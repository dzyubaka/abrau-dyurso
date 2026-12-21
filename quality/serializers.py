from rest_framework import serializers

from core.models import Batch, Department, Equipment
from maintenance.models import MaintenanceWork

from . import laboratory, models, releases


def related_id(source, queryset, *, write_only=False):
    return serializers.PrimaryKeyRelatedField(
        source=source, queryset=queryset, pk_field=serializers.IntegerField(min_value=1),
        write_only=write_only,
    )


class ControlPointSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.ControlPoint
        fields = ('id', 'code', 'name', 'process_code')


class IndicatorSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Indicator
        fields = ('id', 'code', 'name', 'unit', 'indicator_type', 'method_doc_id')


class IndicatorNormSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.IndicatorNorm
        fields = (
            'id', 'indicator_id', 'item_id', 'control_point_id', 'min_value', 'max_value',
            'requirement_text', 'frequency', 'basis_doc_id',
        )


class NormFilters(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1, required=False)
    control_point_id = serializers.IntegerField(min_value=1, required=False)
    indicator_id = serializers.IntegerField(min_value=1, required=False)


class BatchFilters(serializers.Serializer):
    batch_id = serializers.IntegerField(min_value=1, required=False)


class ReportFilters(serializers.Serializer):
    batch_id = serializers.IntegerField(source='sample__batch_id', min_value=1, required=False)
    status = serializers.ChoiceField(choices=models.TestReport.Status, required=False)


class SampleSerializer(serializers.ModelSerializer):
    batch_id = related_id('batch', Batch.objects.all())
    control_point_id = related_id('control_point', models.ControlPoint.objects.all())

    class Meta:
        model = models.Sample
        fields = (
            'id', 'sample_no', 'batch_id', 'control_point_id', 'sampled_at', 'sampled_by_id', 'amount',
        )
        read_only_fields = ('sampled_by_id',)


class MeasurementSerializer(serializers.ModelSerializer):
    batch_id = related_id('batch', Batch.objects.all())
    control_point_id = related_id('control_point', models.ControlPoint.objects.all(), write_only=True)
    indicator_id = related_id('indicator', models.Indicator.objects.all())
    unit = serializers.CharField(source='indicator.unit', read_only=True)

    class Meta:
        model = models.Measurement
        fields = (
            'id', 'batch_id', 'control_point_id', 'indicator_id', 'measured_at', 'measured_by_id',
            'value_num', 'unit', 'is_compliant',
        )
        read_only_fields = ('measured_by_id', 'is_compliant')

    def create(self, validated_data):
        return laboratory.record_measurement(**validated_data)


class TestResultSerializer(serializers.ModelSerializer):
    indicator_id = related_id('indicator', models.Indicator.objects.all())
    value_num = serializers.DecimalField(max_digits=12, decimal_places=4)
    unit = serializers.CharField(source='indicator.unit', read_only=True)
    method_doc_id = serializers.IntegerField(source='indicator.method_doc_id', read_only=True)

    class Meta:
        model = models.TestResult
        fields = (
            'id', 'report_id', 'indicator_id', 'value_num', 'unit', 'method_doc_id',
            'min_value', 'max_value', 'is_compliant',
        )
        read_only_fields = ('report_id', 'min_value', 'max_value', 'is_compliant')

    def create(self, validated_data):
        return laboratory.add_result(**validated_data)


class TestReportSerializer(serializers.ModelSerializer):
    sample_id = related_id('sample', models.Sample.objects.filter(batch__isnull=False))
    batch_id = serializers.IntegerField(source='sample.batch_id', read_only=True)
    control_point_id = serializers.IntegerField(source='sample.control_point_id', read_only=True)
    results = TestResultSerializer(many=True, read_only=True)

    class Meta:
        model = models.TestReport
        fields = (
            'id', 'report_no', 'sample_id', 'batch_id', 'control_point_id', 'report_type', 'tested_on',
            'tester_id', 'status', 'conclusion', 'checked_by_id', 'results',
        )
        read_only_fields = ('tester_id', 'status', 'conclusion', 'checked_by_id')


class NonconformityFilters(serializers.Serializer):
    batch_id = serializers.IntegerField(min_value=1)
    status = serializers.ChoiceField(choices=('open', 'открыто', 'signal', 'closed'), required=False)


class NonconformitySerializer(serializers.ModelSerializer):
    batch_id = serializers.IntegerField(min_value=1)
    batch_ids = serializers.SlugRelatedField(
        source='nonconformitybatch_set', slug_field='batch_id', many=True, read_only=True,
    )
    test_report_id = serializers.PrimaryKeyRelatedField(
        source='test_report', queryset=models.TestReport.objects.filter(status='signed'),
        pk_field=serializers.IntegerField(min_value=1), required=False, allow_null=True,
    )
    measurement_id = serializers.PrimaryKeyRelatedField(
        source='measurement', queryset=models.Measurement.objects.all(),
        pk_field=serializers.IntegerField(min_value=1), required=False, allow_null=True,
    )

    class Meta:
        model = models.Nonconformity
        fields = (
            'id', 'batch_id', 'batch_ids', 'nc_no', 'detected_at', 'detected_by_id', 'source',
            'test_report_id', 'measurement_id', 'description', 'status',
        )
        read_only_fields = ('detected_at', 'detected_by_id', 'status')

    def validate(self, attrs):
        report = attrs.get('test_report')
        measurement = attrs.get('measurement')
        if report and report.sample.batch_id != attrs['batch_id']:
            raise serializers.ValidationError({'test_report_id': 'Протокол другой партии.'})
        if measurement and measurement.batch_id != attrs['batch_id']:
            raise serializers.ValidationError({'measurement_id': 'Замер другой партии.'})
        return attrs

    def create(self, validated_data):
        return releases.register_case(**validated_data)


class CloseCaseSerializer(serializers.Serializer):
    done_note = serializers.CharField(max_length=500)


class BatchReleaseSerializer(serializers.ModelSerializer):
    batch_id = serializers.IntegerField(min_value=1)
    decision = serializers.ChoiceField(choices=('hold', 'lift_hold', 'release'))
    nonconformity_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)

    class Meta:
        model = models.BatchRelease
        fields = (
            'id', 'batch_id', 'decision', 'reason', 'nonconformity_id', 'decided_by_id', 'decided_at',
        )
        read_only_fields = ('decided_by_id', 'decided_at')

    def validate(self, attrs):
        if attrs['decision'] == 'hold' and not attrs.get('reason'):
            raise serializers.ValidationError({'reason': 'Укажите причину удержания.'})
        return attrs

    def create(self, validated_data):
        return releases.decide(**validated_data)


class SanitationPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.SanitationPlan
        fields = (
            'id', 'equipment_id', 'department_id', 'method_doc_id', 'frequency',
            'next_due_on', 'approved_by_id',
        )


class SanitationFilters(serializers.Serializer):
    equipment_id = serializers.IntegerField(min_value=1, required=False)
    department_id = serializers.IntegerField(min_value=1, required=False)
    plan_id = serializers.IntegerField(min_value=1, required=False)
    maintenance_work_id = serializers.IntegerField(min_value=1, required=False)


class SanitationSerializer(serializers.ModelSerializer):
    plan_id = serializers.PrimaryKeyRelatedField(
        source='plan', queryset=models.SanitationPlan.objects.all(), required=False, allow_null=True,
        pk_field=serializers.IntegerField(min_value=1),
    )
    equipment_id = serializers.PrimaryKeyRelatedField(
        source='equipment', queryset=Equipment.objects.all(), required=False, allow_null=True,
        pk_field=serializers.IntegerField(min_value=1),
    )
    department_id = serializers.PrimaryKeyRelatedField(
        source='department', queryset=Department.objects.all(), required=False, allow_null=True,
        pk_field=serializers.IntegerField(min_value=1),
    )
    maintenance_work_id = serializers.PrimaryKeyRelatedField(
        source='maintenance_work', queryset=MaintenanceWork.objects.all(), required=False, allow_null=True,
        pk_field=serializers.IntegerField(min_value=1),
    )
    previous_sanitation_id = serializers.PrimaryKeyRelatedField(
        source='previous_sanitation', queryset=models.Sanitation.objects.all(),
        pk_field=serializers.IntegerField(min_value=1), write_only=True, required=False,
    )

    class Meta:
        model = models.Sanitation
        fields = (
            'id', 'plan_id', 'equipment_id', 'department_id', 'is_unscheduled',
            'maintenance_work_id', 'previous_sanitation_id', 'performed_at', 'operator_id',
            'detergent', 'concentration', 'temperature', 'duration_min', 'checked_by_id',
            'check_result', 'ready_status',
        )
        read_only_fields = ('id', 'is_unscheduled', 'operator_id', 'checked_by_id', 'check_result', 'ready_status')

    def validate_duration_min(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError('Длительность должна быть положительной.')
        return value

    def create(self, validated_data):
        from . import sanitation
        context = self.context
        return sanitation.register_sanitation(
            employee=context['employee'], key=context['key'], fingerprint=context['fingerprint'],
            **validated_data,
        )


class SanitationCheckSerializer(serializers.Serializer):
    check_result = serializers.ChoiceField(choices=('удовлетворительно', 'неудовлетворительно'))
