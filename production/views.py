import hashlib
import json

from decimal import Decimal
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers as drf_serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.serializers import UUIDField

from core.models import Batch, BatchLink, BatchTransfer, Employee, Equipment
from core.serializers import BatchSerializer, BatchTransferSerializer, EmployeeSerializer, EquipmentSerializer
from maintenance import operations as maintenance_operations
from maintenance.models import MaintenanceWork
from maintenance.serializers import MaintenanceWorkSerializer
from quality import models as quality_models, releases, serializers as quality_serializers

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
    payload = {'method': request.method, 'path': request.path_info, 'body': request.data}
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')
    return key, hashlib.sha256(body).hexdigest()


class AcceptedBatchList(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request):
        batches = Batch.objects.filter(status='accepted').select_related('item').order_by('batch_no')
        reports = quality_models.TestReport.objects.filter(
            sample__batch__in=batches,
        ).select_related('sample').prefetch_related('results__indicator').order_by('-tested_on', '-id')
        by_batch = {}
        for report in reports:
            by_batch.setdefault(report.sample.batch_id, []).append(report)
        data = [
            {
                'batch': batch, 'item': batch.item,
                'test_reports': by_batch.get(batch.pk, []),
            }
            for batch in batches
        ]
        return Response(serializers.AcceptedBatchSerializer(data, many=True).data)


class TechCardList(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_techcard'}

    def get(self, request):
        queryset = models.TechCard.objects.filter(doc__status='active').select_related(
            'doc', 'item',
        ).prefetch_related('techcardmaterial_set')
        if 'item_id' in request.query_params:
            filters = drf_serializers.IntegerField(min_value=1).run_validation(
                request.query_params['item_id'],
            )
            queryset = queryset.filter(Q(item_id=filters) | Q(item__isnull=True))
        return Response(serializers.TechCardSerializer(queryset.order_by('id'), many=True).data)


class TechCardDetail(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_techcard'}

    def get(self, request, pk):
        tech_card = get_object_or_404(
            models.TechCard.objects.filter(doc__status='active').select_related('doc').prefetch_related(
                'techcardmaterial_set',
            ), pk=pk,
        )
        data = {
            'tech_card': tech_card,
            'materials': tech_card.techcardmaterial_set.all(),
            'doc': tech_card.doc,
        }
        return Response(serializers.TechCardDetailsSerializer(data).data)


class OperatorList(generics.GenericAPIView):
    required_permissions = {'GET': 'production.add_processingcard'}

    def get(self, request):
        queryset = Employee.objects.filter(
            is_active=True, user__is_active=True,
            user__groups__permissions__content_type__app_label='production',
            user__groups__permissions__codename='register_crushing',
        ).distinct().order_by('personnel_no')
        return Response(EmployeeSerializer(queryset, many=True).data)


class MaterialList(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request):
        queryset = Batch.objects.filter(status__in=('accepted', 'in_storage', 'produced', 'transferred')).select_related('item')
        if 'item_id' in request.query_params:
            item_id = drf_serializers.IntegerField(min_value=1).run_validation(
                request.query_params['item_id'],
            )
            queryset = queryset.filter(item_id=item_id)
        queryset = queryset.annotate(
            available_quantity=ExpressionWrapper(
                F('quantity') - Coalesce(
                    Sum('materialusage__quantity'),
                    Value(Decimal('0'), output_field=DecimalField(max_digits=12, decimal_places=3)),
                ),
                output_field=DecimalField(max_digits=12, decimal_places=3),
            ),
        ).filter(available_quantity__gt=0).order_by('batch_no')
        data = [
            {'batch': batch, 'item': batch.item, 'available_quantity': batch.available_quantity}
            for batch in queryset
        ]
        return Response(serializers.MaterialBatchSerializer(data, many=True).data)


class ProcessingCardList(generics.GenericAPIView):
    required_permissions = {
        'GET': 'production.view_processingcard',
        'POST': 'production.add_processingcard',
    }

    def get(self, request):
        queryset = models.ProcessingCard.objects.select_related(
            'grape_batch', 'tech_card', 'tank', 'technologist', 'operator',
        ).order_by('-created_at', '-id')
        if 'status' in request.query_params:
            queryset = queryset.filter(status=request.query_params['status'])
        if 'grape_batch_id' in request.query_params:
            batch_id = drf_serializers.IntegerField(min_value=1).run_validation(
                request.query_params['grape_batch_id'],
            )
            queryset = queryset.filter(grape_batch_id=batch_id)
        return Response(serializers.ProcessingCardSerializer(queryset, many=True).data)

    def post(self, request):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = serializers.ProcessingCardCreateSerializer(data=request.data, context={
            'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        card = serializer.save()
        return Response(self._details(card), status=201)

    @staticmethod
    def _details(card):
        return {
            'processing_card': serializers.ProcessingCardSerializer(card).data,
            'grape_batch': BatchSerializer(card.grape_batch).data,
            'tech_card': serializers.TechCardDetailsSerializer({
                'tech_card': card.tech_card,
                'materials': card.tech_card.techcardmaterial_set.all(),
                'doc': card.tech_card.doc,
            }).data,
            'tank': EquipmentSerializer(card.tank).data,
        }


class ProcessingCardDetail(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request, pk):
        card = get_object_or_404(
            models.ProcessingCard.objects.select_related(
                'grape_batch', 'tech_card__doc', 'tank', 'technologist', 'operator',
            ).prefetch_related('tech_card__techcardmaterial_set'), pk=pk,
        )
        return Response(ProcessingCardList._details(card))


class EquipmentReadiness(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request, equipment_id):
        equipment = get_object_or_404(Equipment, pk=equipment_id)
        readiness = maintenance_operations.equipment_readiness(equipment)
        sanitation = operations.latest_sanitation(equipment)
        work = MaintenanceWork.objects.filter(
            equipment=equipment,
        ).order_by('-assigned_at', '-id')
        return Response({
            'equipment': EquipmentSerializer(equipment).data,
            'sanitation': ({
                'performed_at': sanitation.performed_at,
                'ready_status': sanitation.ready_status,
            } if sanitation else None),
            'maintenance_work': MaintenanceWorkSerializer(work, many=True).data,
            'ready': readiness['is_ready'],
            'reasons': operations.readiness_reasons(readiness),
        })


class Crushing(generics.GenericAPIView):
    required_permissions = {'POST': 'production.register_crushing'}
    serializer_class = serializers.CrushingCreateSerializer

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'card_id': pk, 'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        operation = serializer.save()
        link = get_object_or_404(
            BatchLink.objects.select_related('source_batch', 'result_batch'), operation=operation,
        )
        card = operation.card
        return Response({
            'process_operation': serializers.ProcessOperationSerializer(operation).data,
            'mash_batch': BatchSerializer(link.result_batch).data,
            'batch_link': {
                'id': link.pk, 'source_batch_id': link.source_batch_id,
                'result_batch_id': link.result_batch_id, 'operation_id': link.operation_id,
                'quantity': link.quantity,
            },
            'processing_card': serializers.ProcessingCardSerializer(card).data,
        }, status=201)


class FermentationContext(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request, pk):
        card = get_object_or_404(models.ProcessingCard.objects.select_related('tech_card__doc'), pk=pk)
        mash_batch = operations.fermentation_batch(card)
        crushing = get_object_or_404(card.operations, operation_type='crushing')
        norms = operations.control_plan(card)
        plan = [
            {
                'control_point': norm.control_point,
                'indicator': norm.indicator,
                'indicator_norm': norm,
            }
            for norm in norms
        ]
        return Response({
            'mash_batch': BatchSerializer(mash_batch).data,
            'crushing_operation': serializers.ProcessOperationSerializer(crushing).data,
            'tech_card': serializers.TechCardDetailsSerializer({
                'tech_card': card.tech_card,
                'materials': card.tech_card.techcardmaterial_set.all(),
                'doc': card.tech_card.doc,
            }).data,
            'control_plan': serializers.ControlPlanEntrySerializer(plan, many=True).data,
        })


class FermentationControlPlan(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request, pk):
        card = get_object_or_404(models.ProcessingCard, pk=pk)
        plan = [
            {
                'control_point': norm.control_point,
                'indicator': norm.indicator,
                'indicator_norm': norm,
            }
            for norm in operations.control_plan(card)
        ]
        return Response(serializers.ControlPlanEntrySerializer(plan, many=True).data)


class FermentationStart(generics.GenericAPIView):
    required_permissions = {'POST': 'production.start_fermentation'}
    serializer_class = serializers.FermentationStartSerializer

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'card_id': pk, 'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        operation = serializer.save()
        mash_batch = operations.fermentation_batch(operation.card)
        usage = models.MaterialUsage.objects.filter(operation=operation).order_by('id')
        return Response({
            'process_operation': serializers.ProcessOperationSerializer(operation).data,
            'batch': BatchSerializer(mash_batch).data,
            'material_usage': serializers.MaterialUsageSerializer(usage, many=True).data,
            'processing_card': serializers.ProcessingCardSerializer(operation.card).data,
        }, status=201)


class FermentationMaterialUsage(generics.GenericAPIView):
    required_permissions = {'POST': 'production.add_materialusage'}
    serializer_class = serializers.MaterialUsageCreateSerializer

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'card_id': pk, 'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        usage = serializer.save()
        return Response(serializers.MaterialUsageSerializer(usage).data, status=201)


class FermentationNonconformities(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request, pk):
        card = get_object_or_404(models.ProcessingCard, pk=pk)
        mash_batch = operations.fermentation_batch(card)
        cases = releases.cases_for_batch(mash_batch.pk)
        return Response(quality_serializers.NonconformitySerializer(cases, many=True).data)


class FermentationMeasurement(generics.GenericAPIView):
    required_permissions = {'POST': 'production.register_fermentationmeasurement'}
    serializer_class = serializers.FermentationMeasurementCreateSerializer

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'card_id': pk, 'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        measurement = serializer.save()
        cases = releases.cases_for_batch(measurement.batch_id).filter(measurement=measurement)
        return Response({
            'measurement': quality_serializers.MeasurementSerializer(measurement).data,
            'nonconformities': quality_serializers.NonconformitySerializer(cases, many=True).data,
        }, status=201)


class FermentationJournal(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request, pk):
        card = get_object_or_404(models.ProcessingCard, pk=pk)
        mash_batch = operations.fermentation_batch(card)
        fermentation = get_object_or_404(card.operations, operation_type='fermentation')
        measurements = quality_models.Measurement.objects.filter(batch=mash_batch).select_related(
            'indicator', 'measured_by',
        ).order_by('measured_at', 'id')
        samples = quality_models.Sample.objects.filter(batch=mash_batch).select_related(
            'sampled_by', 'control_point',
        ).order_by('sampled_at', 'id')
        reports = quality_models.TestReport.objects.filter(sample__batch=mash_batch).select_related(
            'sample', 'tester', 'checked_by',
        ).prefetch_related('results__indicator').order_by('tested_on', 'id')
        return Response({
            'process_operation': serializers.ProcessOperationSerializer(fermentation).data,
            'material_usage': serializers.MaterialUsageSerializer(
                models.MaterialUsage.objects.filter(operation=fermentation).order_by('id'), many=True,
            ).data,
            'measurements': quality_serializers.MeasurementSerializer(measurements, many=True).data,
            'samples': quality_serializers.SampleSerializer(samples, many=True).data,
            'test_reports': quality_serializers.TestReportSerializer(reports, many=True).data,
            'nonconformities': quality_serializers.NonconformitySerializer(
                releases.cases_for_batch(mash_batch.pk), many=True,
            ).data,
        })


class FermentationFinish(generics.GenericAPIView):
    required_permissions = {'POST': 'production.finish_fermentation'}
    serializer_class = serializers.FermentationFinishSerializer

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'card_id': pk, 'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        operation = serializer.save()
        mash_batch = operations.fermentation_batch(operation.card)
        usage = models.MaterialUsage.objects.filter(operation=operation).order_by('id')
        return Response({
            'process_operation': serializers.ProcessOperationSerializer(operation).data,
            'batch': BatchSerializer(mash_batch).data,
            'material_usage': serializers.MaterialUsageSerializer(usage, many=True).data,
            'processing_card': serializers.ProcessingCardSerializer(operation.card).data,
        })




def _pressing_context_data(card):
    mash_batch = operations.fermentation_batch(card)
    measurements = quality_models.Measurement.objects.filter(
        batch=mash_batch,
    ).select_related('indicator', 'measured_by').order_by('measured_at', 'id')
    reports = quality_models.TestReport.objects.filter(
        sample__batch=mash_batch, status=quality_models.TestReport.Status.SIGNED,
    ).select_related('sample', 'tester', 'checked_by').prefetch_related(
        'results__indicator',
    ).order_by('-tested_on', '-id')
    test_reports = [
        {'test_report': report, 'test_results': report.results.all()}
        for report in reports
    ]
    return {
        'processing_card': card,
        'batch': mash_batch,
        'measurements': measurements,
        'test_reports': test_reports,
    }


class PressAuthorization(generics.GenericAPIView):
    required_permissions = {'POST': 'production.authorize_pressing'}

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        card = operations.authorize_pressing(
            card_id=pk, employee=employee, key=key, fingerprint=fingerprint,
        )
        return Response(serializers.PressContextSerializer(_pressing_context_data(card)).data)


class PressingContext(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request, pk):
        card = get_object_or_404(
            models.ProcessingCard.objects.select_related('tech_card', 'operator', 'technologist'),
            pk=pk,
        )
        return Response(serializers.PressContextSerializer(_pressing_context_data(card)).data)


class Pressing(generics.GenericAPIView):
    required_permissions = {
        'GET': 'production.view_processingcard',
        'POST': 'production.register_pressing',
    }
    serializer_class = serializers.PressingCreateSerializer

    def get(self, request, pk):
        card = get_object_or_404(models.ProcessingCard, pk=pk)
        if request.user.groups.filter(
            name__in=('Получатель выжимки', 'П1 · Получатель выжимки'),
        ).exists():
            from rest_framework.exceptions import NotFound
            raise NotFound()
        return Response(serializers.PressingResultSerializer(operations.pressing_result(card)).data)

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'card_id': pk, 'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        operation = serializer.save()
        return Response(serializers.PressingResultSerializer(
            operations.pressing_result(operation.card),
        ).data, status=201)


class PomaceQuality(generics.GenericAPIView):
    required_permissions = {'GET': 'production.view_processingcard'}

    def get(self, request, pk):
        card = get_object_or_404(models.ProcessingCard, pk=pk)
        result = operations.pomace_quality(card)
        return Response(serializers.PomaceQualitySerializer(result).data)


class PomaceTransferList(generics.GenericAPIView):
    required_permissions = {
        'GET': 'core.view_batchtransfer',
        'POST': 'production.add_pomacetransfer',
    }
    serializer_class = serializers.PomaceTransferCreateSerializer

    def get(self, request, pk):
        card = get_object_or_404(models.ProcessingCard, pk=pk)
        transfers = BatchTransfer.objects.filter(
            batch__incoming_links__operation__card=card,
            batch__incoming_links__operation__operation_type='pressing',
        )
        if request.user.groups.filter(
            name__in=('Получатель выжимки', 'П1 · Получатель выжимки'),
        ).exists():
            employee = current_employee(request)
            transfers = transfers.filter(to_department_id=employee.department_id)
        transfers = transfers.select_related('batch').distinct().order_by('transferred_at', 'id')
        return Response(BatchTransferSerializer(transfers, many=True).data)

    def post(self, request, pk):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'card_id': pk, 'employee': employee, 'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        transfer = serializer.save()
        card = get_object_or_404(models.ProcessingCard, pk=pk)
        return Response(serializers.PomaceTransferResultSerializer({
            'batch_transfer': transfer, 'batch': transfer.batch, 'processing_card': card,
        }).data, status=201)


class PomaceTransferDetail(generics.GenericAPIView):
    required_permissions = {'GET': 'core.view_batchtransfer'}

    def get(self, request, pk, transfer_id):
        transfer = get_object_or_404(
            BatchTransfer.objects.select_related('batch'),
            pk=transfer_id,
            batch__incoming_links__operation__card_id=pk,
            batch__incoming_links__operation__operation_type='pressing',
        )
        if request.user.groups.filter(
            name__in=('Получатель выжимки', 'П1 · Получатель выжимки'),
        ).exists():
            employee = current_employee(request)
            if transfer.to_department_id != employee.department_id:
                from rest_framework.exceptions import NotFound
                raise NotFound()
        card = get_object_or_404(models.ProcessingCard, pk=pk)
        return Response(serializers.PomaceTransferResultSerializer({
            'batch_transfer': transfer, 'batch': transfer.batch, 'processing_card': card,
        }).data)


class PomaceTransferConfirm(generics.GenericAPIView):
    required_permissions = {'POST': 'production.confirm_pomacetransfer'}
    serializer_class = serializers.PomaceTransferConfirmSerializer

    def post(self, request, pk, transfer_id):
        employee = current_employee(request)
        key, fingerprint = request_idempotency(request)
        serializer = self.get_serializer(data=request.data, context={
            'card_id': pk, 'transfer_id': transfer_id, 'employee': employee,
            'key': key, 'fingerprint': fingerprint,
        })
        serializer.is_valid(raise_exception=True)
        transfer = serializer.save()
        card = get_object_or_404(models.ProcessingCard, pk=pk)
        return Response(serializers.PomaceTransferResultSerializer({
            'batch_transfer': transfer, 'batch': transfer.batch, 'processing_card': card,
        }).data)


class IncomingPomaceTransferList(generics.GenericAPIView):
    required_permissions = {'GET': 'core.view_batchtransfer'}

    def get(self, request):
        employee = current_employee(request)
        if employee.department_id is None:
            return Response([])
        transfers = BatchTransfer.objects.filter(
            to_department_id=employee.department_id,
            received_at__isnull=True,
            batch__incoming_links__operation__operation_type='pressing',
        ).select_related('batch').distinct().order_by('transferred_at', 'id')
        data = []
        for transfer in transfers:
            link = transfer.batch.incoming_links.filter(
                operation__operation_type='pressing',
            ).select_related('operation').first()
            if link:
                data.append({
                    'card_id': link.operation.card_id,
                    'batch_transfer': transfer,
                    'batch': transfer.batch,
                })
        return Response(serializers.PomaceTransferInboxSerializer(data, many=True).data)
