from rest_framework import serializers

from core.models import Batch

from . import laboratory, models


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
