import hashlib
import json

from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from rest_framework import generics
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.serializers import UUIDField

from core.models import Batch

from . import laboratory, models, releases, serializers


def current_employee(request):
    employee = getattr(request.user, 'employee', None)
    if not employee or not employee.is_active:
        raise PermissionDenied()
    return employee


class ControlPointList(generics.ListAPIView):
    required_permissions = {'GET': 'quality.view_controlpoint'}
    queryset = models.ControlPoint.objects.order_by('code')
    serializer_class = serializers.ControlPointSerializer


class IndicatorList(generics.ListAPIView):
    required_permissions = {'GET': 'quality.view_indicator'}
    queryset = models.Indicator.objects.order_by('code')
    serializer_class = serializers.IndicatorSerializer


class IndicatorNormList(generics.ListAPIView):
    required_permissions = {'GET': 'quality.view_indicatornorm'}
    serializer_class = serializers.IndicatorNormSerializer

    def get_queryset(self):
        filters = serializers.NormFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return models.IndicatorNorm.objects.filter(**filters.validated_data).order_by('id')


class SampleList(generics.ListCreateAPIView):
    required_permissions = {'GET': 'quality.view_sample', 'POST': 'quality.add_sample'}
    serializer_class = serializers.SampleSerializer

    def get_queryset(self):
        filters = serializers.BatchFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return models.Sample.objects.filter(
            batch__isnull=False, **filters.validated_data,
        ).order_by('-sampled_at', '-id')

    def perform_create(self, serializer):
        serializer.save(sampled_by=current_employee(self.request))


class SampleDetail(generics.RetrieveAPIView):
    required_permissions = {'GET': 'quality.view_sample'}
    queryset = models.Sample.objects.filter(batch__isnull=False)
    serializer_class = serializers.SampleSerializer


class MeasurementList(generics.ListCreateAPIView):
    required_permissions = {'GET': 'quality.view_measurement', 'POST': 'quality.add_measurement'}
    serializer_class = serializers.MeasurementSerializer

    def get_queryset(self):
        filters = serializers.BatchFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return models.Measurement.objects.select_related('indicator').filter(
            batch__isnull=False, **filters.validated_data,
        ).order_by('-measured_at', '-id')

    def perform_create(self, serializer):
        serializer.save(measured_by=current_employee(self.request))


class TestReportViewMixin:
    serializer_class = serializers.TestReportSerializer
    queryset = models.TestReport.objects.filter(sample__batch__isnull=False).select_related(
        'sample',
    ).prefetch_related(
        Prefetch('results', queryset=models.TestResult.objects.select_related('indicator').order_by('id')),
    )


class TestReportList(TestReportViewMixin, generics.ListCreateAPIView):
    required_permissions = {'GET': 'quality.view_testreport', 'POST': 'quality.add_testreport'}

    def get_queryset(self):
        filters = serializers.ReportFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return super().get_queryset().filter(**filters.validated_data).order_by('-tested_on', '-id')

    def perform_create(self, serializer):
        serializer.save(tester=current_employee(self.request))


class TestReportDetail(TestReportViewMixin, generics.RetrieveAPIView):
    required_permissions = {'GET': 'quality.view_testreport'}


class TestResultCreate(generics.CreateAPIView):
    required_permissions = {'POST': 'quality.add_testresult'}
    serializer_class = serializers.TestResultSerializer

    def perform_create(self, serializer):
        serializer.save(report_id=self.kwargs['pk'], employee=current_employee(self.request))


class SignTestReport(TestReportViewMixin, generics.GenericAPIView):
    required_permissions = {'POST': 'quality.sign_testreport'}

    def post(self, request, pk):
        laboratory.sign_report(report_id=pk, employee=current_employee(request))
        return Response(self.get_serializer(self.get_object()).data)


class NonconformityList(generics.ListCreateAPIView):
    required_permissions = {'GET': 'quality.view_nonconformity', 'POST': 'quality.add_nonconformity'}
    serializer_class = serializers.NonconformitySerializer

    def get_queryset(self):
        filters = serializers.NonconformityFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        cases = releases.cases_for_batch(filters.validated_data['batch_id']).prefetch_related(
            'nonconformitybatch_set',
        )
        status = filters.validated_data.get('status')
        if status in ('open', 'открыто'):
            return cases.exclude(status='closed')
        if status:
            return cases.filter(status=status)
        return cases

    def perform_create(self, serializer):
        serializer.save(employee=current_employee(self.request))


class CloseNonconformity(generics.GenericAPIView):
    required_permissions = {'POST': 'quality.change_nonconformity'}
    serializer_class = serializers.CloseCaseSerializer

    def post(self, request, pk):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        case = releases.close_case(
            case_id=pk, employee=current_employee(request), **serializer.validated_data,
        )
        return Response(serializers.NonconformitySerializer(case).data)


class BatchReleaseCreate(generics.CreateAPIView):
    required_permissions = {'POST': 'quality.add_batchrelease'}
    serializer_class = serializers.BatchReleaseSerializer

    def perform_create(self, serializer):
        key = self.request.headers.get('Idempotency-Key')
        fingerprint = None
        if key is not None:
            key = UUIDField().run_validation(key)
            body = json.dumps(self.request.data, sort_keys=True).encode()
            fingerprint = hashlib.sha256(body).hexdigest()
        serializer.save(employee=current_employee(self.request), key=key, fingerprint=fingerprint)


class ReleaseCheck(generics.GenericAPIView):
    required_permissions = {'GET': 'core.view_batch'}

    def get(self, request, pk):
        if not request.user.has_perms(('quality.view_testreport', 'quality.view_nonconformity')):
            raise PermissionDenied()
        batch = get_object_or_404(Batch, pk=pk)
        return Response(releases.release_check(batch, releases.latest_decision(batch)))


class ReleaseDecision(generics.GenericAPIView):
    required_permissions = {'GET': 'quality.view_batchrelease'}
    serializer_class = serializers.BatchReleaseSerializer

    def get(self, request, pk):
        batch = get_object_or_404(Batch, pk=pk)
        decision = releases.latest_decision(batch)
        if not decision:
            raise NotFound()
        return Response({**self.get_serializer(decision).data, **releases.release_status(batch, decision)})
