import hashlib
import json

from django.shortcuts import get_object_or_404
from rest_framework import generics
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.serializers import UUIDField

from core.models import Equipment

from . import models, operations, serializers


def current_employee(request):
    employee = getattr(request.user, 'employee', None)
    if employee is None or not employee.is_active:
        raise PermissionDenied()
    return employee


def request_idempotency(request):
    raw_key = request.headers.get('Idempotency-Key')
    if not raw_key:
        raise ValidationError({'Idempotency-Key': 'Заголовок Idempotency-Key обязателен.'})
    key = UUIDField().run_validation(raw_key)
    payload = {
        'method': request.method,
        'path': request.path_info,
        'body': request.data,
    }
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode('utf-8')
    return key, hashlib.sha256(body).hexdigest()


class MaintenanceNormListCreate(generics.GenericAPIView):
    required_permissions = {
        'GET': 'maintenance.view_maintenancenorm',
        'POST': 'maintenance.add_maintenancenorm',
    }
    serializer_class = serializers.MaintenanceNormCreateSerializer

    def get(self, request):
        queryset = models.MaintenanceNorm.objects.select_related('equipment', 'doc').order_by('id')
        if 'equipment_id' in request.query_params:
            queryset = queryset.filter(equipment_id=request.query_params['equipment_id'])
        return Response(serializers.MaintenanceNormSerializer(queryset, many=True).data)

    def post(self, request):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        norm = serializer.save()
        return Response(serializers.MaintenanceNormSerializer(norm).data, status=201)


class PMScheduleListCreate(generics.GenericAPIView):
    required_permissions = {
        'GET': 'maintenance.view_pmschedule',
        'POST': 'maintenance.add_pmschedule',
    }
    serializer_class = serializers.PMScheduleCreateSerializer

    def get(self, request):
        queryset = models.PMSchedule.objects.select_related(
            'compiled_by', 'approved_by',
        ).order_by('-period_start', '-version', '-id')
        if 'status' in request.query_params:
            queryset = queryset.filter(status=request.query_params['status'])
        return Response(serializers.PMScheduleSerializer(queryset, many=True).data)

    def post(self, request):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        schedule = serializer.save()
        return Response(serializers.PMScheduleSerializer(schedule).data, status=201)


class PMScheduleDetail(generics.RetrieveAPIView):
    required_permissions = {'GET': 'maintenance.view_pmschedule'}
    queryset = models.PMSchedule.objects.select_related('compiled_by', 'approved_by')
    serializer_class = serializers.PMScheduleSerializer


class PMScheduleItems(generics.GenericAPIView):
    required_permissions = {
        'GET': 'maintenance.view_pmscheduleitem',
        'POST': 'maintenance.add_pmscheduleitem',
    }
    serializer_class = serializers.PMScheduleItemCreateSerializer

    def get(self, request, pk):
        schedule = get_object_or_404(models.PMSchedule, pk=pk)
        queryset = models.PMScheduleItem.objects.filter(schedule=schedule).select_related(
            'equipment', 'norm',
        ).order_by('planned_date', 'id')
        return Response(serializers.PMScheduleItemSerializer(queryset, many=True).data)

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'employee': employee, 'schedule_id': pk,
            'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        item = serializer.save()
        return Response(serializers.PMScheduleItemSerializer(item).data, status=201)


class PMScheduleApprove(generics.GenericAPIView):
    required_permissions = {'POST': 'maintenance.approve_pmschedule'}

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        schedule = operations.approve_pm_schedule(
            schedule_id=pk, employee=employee, key=key, fingerprint=fingerprint,
        )
        return Response(serializers.PMScheduleSerializer(schedule).data)


class RepairRequestCreate(generics.GenericAPIView):
    required_permissions = {'POST': 'maintenance.add_repairrequest'}
    serializer_class = serializers.RepairRequestCreateSerializer

    def post(self, request):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        return Response(serializers.RepairRequestSerializer(serializer.save()).data, status=201)


class MaintenanceWorkCreate(generics.GenericAPIView):
    required_permissions = {'POST': 'maintenance.add_maintenancework'}
    serializer_class = serializers.AssignWorkSerializer

    def post(self, request):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        return Response(serializers.MaintenanceWorkSerializer(serializer.save()).data, status=201)


class MaintenanceWorkDetail(generics.RetrieveAPIView):
    required_permissions = {'GET': 'maintenance.view_maintenancework'}
    queryset = models.MaintenanceWork.objects.select_related(
        'equipment', 'request', 'executor', 'assigned_by', 'accepted_by',
    )
    serializer_class = serializers.MaintenanceWorkSerializer


class CompleteMaintenanceWork(generics.GenericAPIView):
    required_permissions = {'POST': 'maintenance.complete_maintenancework'}
    serializer_class = serializers.CompleteWorkSerializer

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'employee': employee, 'work_id': pk, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        work = serializer.save()
        return Response(serializers.MaintenanceWorkSerializer(work).data)


class CalibrationReportCreate(generics.GenericAPIView):
    required_permissions = {'POST': 'maintenance.add_calibrationreport'}
    serializer_class = serializers.CalibrationReportCreateSerializer

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'employee': employee, 'work_id': pk, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        return Response(serializers.CalibrationReportSerializer(serializer.save()).data, status=201)


class WorkAcceptance(generics.GenericAPIView):
    required_permissions = {'POST': 'maintenance.accept_maintenancework'}
    serializer_class = serializers.AcceptanceDecisionSerializer

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        work = operations.decide_acceptance(
            work_id=pk,
            employee=employee,
            key=key,
            fingerprint=fingerprint,
            **serializer.validated_data,
        )
        return Response(serializers.MaintenanceWorkSerializer(work).data)


class DowntimeListCreate(generics.GenericAPIView):
    required_permissions = {
        'GET': 'maintenance.view_downtime',
        'POST': 'maintenance.add_downtime',
    }
    serializer_class = serializers.DowntimeCreateSerializer

    def get(self, request):
        queryset = models.Downtime.objects.select_related('equipment').order_by('-started_at', '-id')
        if 'equipment_id' in request.query_params:
            raw_equipment_id = request.query_params['equipment_id']
            try:
                equipment_id = int(raw_equipment_id)
                if equipment_id < 1:
                    raise ValueError
            except (TypeError, ValueError):
                raise ValidationError({
                    'equipment_id': 'Укажите положительный целочисленный ID оборудования.',
                })
            queryset = queryset.filter(equipment_id=equipment_id)
        return Response(serializers.DowntimeSerializer(queryset, many=True).data)

    def post(self, request):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        return Response(serializers.DowntimeSerializer(serializer.save()).data, status=201)


class DowntimeClose(generics.GenericAPIView):
    required_permissions = {'PATCH': 'maintenance.change_downtime'}
    serializer_class = serializers.DowntimeCloseSerializer

    def patch(self, request, pk):
        employee = current_employee(request)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        downtime = operations.close_downtime(
            downtime_id=pk, employee=employee, **serializer.validated_data,
        )
        return Response(serializers.DowntimeSerializer(downtime).data)


class EquipmentMaintenanceHistory(generics.GenericAPIView):
    required_permissions = {'GET': 'maintenance.view_maintenancework'}

    def get(self, request, equipment_id):
        if not request.user.has_perm('maintenance.view_downtime'):
            raise PermissionDenied()
        equipment = get_object_or_404(Equipment, pk=equipment_id)
        works = models.MaintenanceWork.objects.filter(
            equipment=equipment,
        ).order_by('-assigned_at', '-id')
        downtimes = models.Downtime.objects.filter(
            equipment=equipment,
        ).order_by('-started_at', '-id')
        return Response({
            'equipment_id': equipment.pk,
            'readiness': operations.equipment_readiness(equipment),
            'works': serializers.MaintenanceWorkSerializer(works, many=True).data,
            'downtimes': serializers.DowntimeSerializer(downtimes, many=True).data,
        })
