from django.db.models import Prefetch
from rest_framework import generics
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from . import laboratory, models, serializers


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
