from rest_framework import serializers

from core.models import Employee, Equipment, NormativeDocument

from . import models, operations


def related_id(source, queryset, *, required=True, allow_null=False):
    return serializers.PrimaryKeyRelatedField(
        source=source,
        queryset=queryset,
        pk_field=serializers.IntegerField(min_value=1),
        required=required,
        allow_null=allow_null,
    )


class MaintenanceNormCreateSerializer(serializers.Serializer):
    equipment_id = related_id('equipment', Equipment.objects.all())
    work_type = serializers.ChoiceField(choices=('maintenance', 'repair', 'calibration'))
    interval_days = serializers.IntegerField(min_value=1, max_value=32767, required=False, allow_null=True)
    labor_hours = serializers.DecimalField(
        max_digits=6, decimal_places=2, min_value=0, required=False, allow_null=True,
    )
    downtime_hours = serializers.DecimalField(
        max_digits=6, decimal_places=2, min_value=0, required=False, allow_null=True,
    )
    doc_id = related_id('doc', NormativeDocument.objects.all(), required=False, allow_null=True)

    def validate(self, attrs):
        if all(attrs.get(field) is None for field in ('interval_days', 'labor_hours', 'downtime_hours')):
            raise serializers.ValidationError(
                'Укажите периодичность, трудоёмкость или плановую длительность простоя.'
            )
        return attrs

    def create(self, validated_data):
        return operations.create_maintenance_norm(
            employee=self.context['employee'],
            key=self.context['key'],
            fingerprint=self.context['fingerprint'],
            **validated_data,
        )


class MaintenanceNormSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.MaintenanceNorm
        fields = (
            'id', 'equipment_id', 'work_type', 'interval_days',
            'labor_hours', 'downtime_hours', 'doc_id',
        )
        read_only_fields = fields


class PMScheduleCreateSerializer(serializers.Serializer):
    period_start = serializers.DateField()
    period_end = serializers.DateField()
    version = serializers.IntegerField(min_value=1, max_value=32767)

    def validate(self, attrs):
        if attrs['period_end'] < attrs['period_start']:
            raise serializers.ValidationError({
                'period_end': 'Конец периода не может быть раньше его начала.',
            })
        return attrs

    def create(self, validated_data):
        return operations.create_pm_schedule(
            employee=self.context['employee'],
            key=self.context['key'],
            fingerprint=self.context['fingerprint'],
            **validated_data,
        )


class PMScheduleItemCreateSerializer(serializers.Serializer):
    equipment_id = related_id('equipment', Equipment.objects.all())
    norm_id = related_id('norm', models.MaintenanceNorm.objects.select_related('equipment'))
    planned_date = serializers.DateField()
    planned_labor_hours = serializers.DecimalField(
        max_digits=6, decimal_places=2, min_value=0, required=False, allow_null=True,
    )
    window_agreed = serializers.BooleanField(required=False, allow_null=True)

    def create(self, validated_data):
        return operations.add_pm_schedule_item(
            schedule_id=self.context['schedule_id'],
            employee=self.context['employee'],
            key=self.context['key'],
            fingerprint=self.context['fingerprint'],
            **validated_data,
        )


class PMScheduleItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.PMScheduleItem
        fields = (
            'id', 'schedule_id', 'equipment_id', 'norm_id', 'planned_date',
            'planned_labor_hours', 'window_agreed', 'status',
        )
        read_only_fields = fields


class PMScheduleSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.PMSchedule
        fields = (
            'id', 'period_start', 'period_end', 'version', 'compiled_by_id',
            'approved_by_id', 'approved_on', 'status',
        )
        read_only_fields = fields


class RepairRequestCreateSerializer(serializers.Serializer):
    equipment_id = related_id('equipment', Equipment.objects.all())
    failure_description = serializers.CharField(max_length=1000, allow_blank=False, trim_whitespace=True)
    priority = serializers.ChoiceField(choices=('normal', 'high', 'urgent'))

    def create(self, validated_data):
        return operations.register_repair_request(
            employee=self.context['employee'],
            key=self.context['key'],
            fingerprint=self.context['fingerprint'],
            **validated_data,
        )


class RepairRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.RepairRequest
        fields = (
            'id', 'request_no', 'equipment_id', 'registered_at', 'requested_by_id',
            'failure_description', 'priority', 'status',
        )
        read_only_fields = fields


class AssignWorkSerializer(serializers.Serializer):
    equipment_id = related_id('equipment', Equipment.objects.all())
    work_type = serializers.ChoiceField(choices=('maintenance', 'repair', 'calibration'))
    executor_id = related_id(
        'executor', Employee.objects.filter(is_active=True, user__is_active=True),
    )
    schedule_item_id = related_id(
        'schedule_item', models.PMScheduleItem.objects.select_related('schedule', 'norm'),
        required=False,
    )
    request_id = related_id('request', models.RepairRequest.objects.all(), required=False)

    def validate(self, attrs):
        if attrs.get('schedule_item') is None and attrs.get('request') is None:
            raise serializers.ValidationError('Укажите заявку на ремонт или позицию графика ППР.')
        return attrs

    def create(self, validated_data):
        return operations.assign_work(
            employee=self.context['employee'],
            key=self.context['key'],
            fingerprint=self.context['fingerprint'],
            **validated_data,
        )


class MaintenanceWorkSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.MaintenanceWork
        fields = (
            'id', 'work_no', 'equipment_id', 'work_type', 'schedule_item_id', 'request_id',
            'assigned_by_id', 'executor_id', 'assigned_at', 'started_at', 'finished_at',
            'labor_hours_fact', 'result_description', 'act_no', 'accepted_by_id',
            'accepted_at', 'status',
        )
        read_only_fields = fields


class CompleteWorkSerializer(serializers.Serializer):
    started_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField()
    labor_hours_fact = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=0)
    result_description = serializers.CharField(max_length=1000, allow_blank=False, trim_whitespace=True)
    act_no = serializers.CharField(max_length=30, allow_blank=False, trim_whitespace=True)

    def save(self, **kwargs):
        return operations.complete_work(
            work_id=self.context['work_id'],
            employee=self.context['employee'],
            key=self.context['key'],
            fingerprint=self.context['fingerprint'],
            **self.validated_data,
        )


class CalibrationReportCreateSerializer(serializers.Serializer):
    report_no = serializers.CharField(
        max_length=30,
        allow_blank=False,
        trim_whitespace=True,
    )
    method_doc_id = related_id('method_doc', NormativeDocument.objects.all())
    calibrated_on = serializers.DateField()
    result = serializers.ChoiceField(choices=('pass', 'fail'))
    error_value = serializers.DecimalField(
        max_digits=12, decimal_places=4, required=False, allow_null=True,
    )
    next_due_on = serializers.DateField(required=False, allow_null=True)

    def validate(self, attrs):
        from django.utils import timezone

        if attrs['calibrated_on'] > timezone.localdate():
            raise serializers.ValidationError({
                'calibrated_on': 'Дата калибровки не может быть в будущем.',
            })
        if attrs.get('next_due_on') is not None and attrs['next_due_on'] < attrs['calibrated_on']:
            raise serializers.ValidationError({
                'next_due_on': 'Следующая дата калибровки не может быть раньше даты проведения.',
            })
        return attrs

    def create(self, validated_data):
        return operations.add_calibration_report(
            work_id=self.context['work_id'],
            employee=self.context['employee'],
            key=self.context['key'],
            fingerprint=self.context['fingerprint'],
            **validated_data,
        )


class CalibrationReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.CalibrationReport
        fields = (
            'id', 'report_no', 'work_id', 'equipment_id', 'method_doc_id', 'calibrated_on',
            'executor_id', 'result', 'error_value', 'next_due_on',
        )
        read_only_fields = fields


class AcceptanceDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=('accept', 'return'))
    reason = serializers.CharField(max_length=1000, allow_blank=False, required=False, trim_whitespace=True)

    def validate(self, attrs):
        if attrs['decision'] == 'return' and not attrs.get('reason'):
            raise serializers.ValidationError({'reason': 'Укажите причину возврата.'})
        if attrs['decision'] == 'accept' and attrs.get('reason'):
            raise serializers.ValidationError({'reason': 'Причина указывается только при возврате.'})
        return attrs


class DowntimeCreateSerializer(serializers.Serializer):
    equipment_id = related_id('equipment', Equipment.objects.all())
    started_at = serializers.DateTimeField()
    finished_at = serializers.DateTimeField(required=False, allow_null=True)
    reason = serializers.CharField(max_length=30, allow_blank=False, trim_whitespace=True)
    request_id = related_id('request', models.RepairRequest.objects.all(), required=False)
    work_id = related_id('work', models.MaintenanceWork.objects.all(), required=False)

    def validate(self, attrs):
        finished_at = attrs.get('finished_at')
        if finished_at is not None and finished_at < attrs['started_at']:
            raise serializers.ValidationError({
                'finished_at': 'Окончание простоя не может быть раньше начала.',
            })
        return attrs

    def create(self, validated_data):
        return operations.register_downtime(
            employee=self.context['employee'],
            key=self.context['key'],
            fingerprint=self.context['fingerprint'],
            **validated_data,
        )


class DowntimeCloseSerializer(serializers.Serializer):
    finished_at = serializers.DateTimeField()


class DowntimeSerializer(serializers.ModelSerializer):
    duration_minutes = serializers.SerializerMethodField()

    class Meta:
        model = models.Downtime
        fields = (
            'id', 'equipment_id', 'started_at', 'finished_at', 'duration_minutes',
            'reason', 'request_id', 'work_id', 'sanitation_id', 'recorded_by_id',
        )
        read_only_fields = fields

    def get_duration_minutes(self, obj):
        return operations.downtime_duration(obj)
