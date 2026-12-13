from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from innovation.models import (
    CommitteeDecision, CommitteeMeeting, ProductIdea, ProductProject, Prototype, Recipe,
)
from maintenance.models import Downtime, MaintenanceWork
from production.models import ProcessingCard, ProcessOperation, TechCard
from quality.models import CorrectiveAction, Indicator, Measurement, Sample, Sanitation
from storage.models import StockOperation, StorageLocation

from .models import (
    AuditLog, Batch, BatchLink, BatchTransfer, Department, Employee, Equipment, Item,
    NormativeDocument,
)


class ModelIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.now = timezone.now()
        cls.dept = Department.objects.create(code='P1', name='Производство', dept_type='цех')
        cls.employee = Employee.objects.create(
            personnel_no='01', full_name='Иван Иванов', position='Технолог', department=cls.dept,
        )
        cls.tank = Equipment.objects.create(
            inventory_no='T1', name='Ёмкость', equipment_type='tank', department=cls.dept,
            status='active',
        )
        cls.item = Item.objects.create(code='G', name='Виноград', item_type='raw', unit='кг')
        cls.batch = Batch.objects.create(
            batch_no='B1', item=cls.item, quantity='25.125', created_at=cls.now, status='accepted',
        )

    def test_employee_account_is_unique_and_audit_keeps_author(self):
        user = get_user_model().objects.create_user(username='worker')
        self.employee.user = user
        self.employee.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Employee.objects.create(
                user_id=user.pk, personnel_no='02', full_name='Анна Смирнова',
                position='Оператор', department=self.dept,
            )
        entry = AuditLog.objects.create(
            user=user, logged_at=self.now, object_type='batch', object_id=self.batch.pk, action='add',
        )
        entry.refresh_from_db()
        self.assertEqual(entry.user.employee, self.employee)
        with self.assertRaises(ProtectedError):
            user.delete()

    def test_operation_links_input_and_output_batches(self):
        doc = NormativeDocument.objects.create(doc_type='tech_card', title='Карта', status='active')
        card = ProcessingCard.objects.create(
            card_no='C1', grape_batch=self.batch, technologist=self.employee,
            tech_card=TechCard.objects.create(doc=doc, route='Дробление'),
            operator=self.employee, created_at=self.now, status='crushed',
        )
        operation = ProcessOperation.objects.create(
            card=card, operation_type='crush', operator=self.employee, started_at=self.now,
        )
        result = Batch.objects.create(
            batch_no='B2', quantity='22.625', equipment=self.tank, created_at=self.now,
            item=Item.objects.create(code='M', name='Мезга', item_type='intermediate', unit='кг'),
            status='processing',
        )
        BatchLink.objects.create(
            source_batch=self.batch, result_batch=result, operation=operation,
            quantity=self.batch.quantity,
        )
        link = result.incoming_links.get()
        self.assertEqual(link.operation.card.grape_batch, link.source_batch)
        self.assertEqual(str(link.quantity), '25.125')
        with self.assertRaises(ProtectedError):
            operation.delete()

    def test_transfer_connects_stock_and_quality_control(self):
        warehouse = Department.objects.create(code='P5', name='Склад', dept_type='warehouse')
        transfer = BatchTransfer.objects.create(
            act_no='A1', batch=self.batch, quantity=10, from_department=self.dept,
            to_department=warehouse, transferred_by=self.employee, transferred_at=self.now,
        )
        location = StorageLocation.objects.create(
            code='L1', name='Зона 1', location_type='zone', department=warehouse, status='occupied',
        )
        StockOperation.objects.create(
            op_no='O1', op_type='receipt', op_at=self.now, batch=self.batch, transfer=transfer,
            quantity=10, to_location=location, employee=self.employee,
        )
        measurement = Measurement.objects.create(
            indicator=Indicator.objects.create(code='T', name='Температура', indicator_type='physical'),
            location=location, measured_by=self.employee, measured_at=self.now, value_num='29.0001',
        )
        action = CorrectiveAction(
            action_text='Проверить охлаждение', responsible=self.employee,
            due_date=self.now.date(), status='open',
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            action.save()
        action.measurement = measurement
        action.save()
        self.assertEqual(action.measurement.location.incoming_operations.get().transfer, transfer)
        for obj in (warehouse, self.batch, self.dept):
            with self.assertRaises(ProtectedError):
                obj.delete()

    def test_downtime_links_work_and_sanitation(self):
        work = MaintenanceWork.objects.create(
            work_no='W1', equipment=self.tank, work_type='repair', assigned_by=self.employee,
            executor=self.employee, assigned_at=self.now, status='assigned',
        )
        sanitation = Sanitation.objects.create(
            equipment=self.tank, maintenance_work=work, is_unscheduled=True, performed_at=self.now,
            operator=self.employee, ready_status='pending',
        )
        Downtime.objects.create(
            equipment=self.tank, started_at=self.now, reason='sanitation', work=work,
            sanitation=sanitation, recorded_by=self.employee,
        )
        self.assertEqual(work.downtime_set.get().sanitation.maintenance_work, work)

    def test_sample_requires_batch_or_prototype_and_versions_are_unique(self):
        sample = Sample(sample_no='S1', sampled_at=self.now, sampled_by=self.employee)
        with self.assertRaises(IntegrityError), transaction.atomic():
            sample.save()
        sample.batch = self.batch
        sample.save()
        day = self.now.date()
        idea = ProductIdea.objects.create(
            idea_no='I1', title='Масло', source='internal', received_on=day,
            manager=self.employee, status='approved',
        )
        meeting = CommitteeMeeting.objects.create(
            protocol_no='M1', meeting_date=day, chair=self.employee, secretary=self.employee,
        )
        project = ProductProject.objects.create(
            project_no='P1', idea=idea, manager=self.employee, status='active',
            decision=CommitteeDecision.objects.create(idea=idea, meeting=meeting, decision='approve'),
        )
        recipe = Recipe.objects.create(
            recipe_no='R1', version=1, project=project, status='draft', developed_by=self.employee,
        )
        prototype = Prototype.objects.create(
            project=project, recipe=recipe, version_no=1, made_on=day,
            made_by=self.employee, status='testing',
        )
        prototype.samples.create(sample_no='S2', sampled_at=self.now, sampled_by=self.employee)
        self.assertEqual(Sample.objects.get(sample_no='S2').prototype.recipe.project, project)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Recipe.objects.create(
                recipe_no='R1', version=1, status='draft', developed_by=self.employee,
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Prototype.objects.create(
                project=project, recipe=recipe, version_no=1, made_on=day,
                made_by=self.employee, status='testing',
            )
