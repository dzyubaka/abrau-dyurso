from calendar import monthrange
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from core.models import AuditLog, Department, Employee, Equipment, NormativeDocument
from quality.models import Sanitation, SanitationPlan

from .models import MaintenanceNorm, MaintenanceWork, PMSchedule, PMScheduleItem, RepairRequest
from .roles import create_maintenance_roles


@override_settings(DEBUG=True)
class MaintenanceApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_core')
        cls.mechanic = Employee.objects.select_related('user').get(user__username='core_mechanic')
        cls.mechanic.user.groups.add(Group.objects.get(name='П2 · Выполнение ТОиР'))
        cls.equipment = Equipment.objects.get(inventory_no='CORE-T-01')
        cls.method = NormativeDocument.objects.get(doc_number='CORE-DOC-01')
        cls.production = Department.objects.get(code='CORE-PROD')
        cls.mechanics = Department.objects.get(code='CORE-MECH')

        cls.master = cls.make_employee(
            'p2_master', 'Мастер цеха', cls.production, 'П2 · Регистрация заявок и простоев',
        )
        cls.chief = cls.make_employee(
            'p2_chief', 'Главный механик', cls.mechanics, 'П2 · Назначение и приёмка ТОиР',
        )
        cls.kipia = cls.make_employee(
            'p2_kipia', 'Специалист КИПиА', cls.mechanics, 'П2 · Калибровка',
        )
        cls.other_mechanic = cls.make_employee(
            'p2_other_mechanic', 'Механик', cls.mechanics, 'П2 · Выполнение ТОиР',
        )
        cls.planner = cls.make_employee(
            'p2_planner', 'Плановик', cls.mechanics, 'П2 · Планирование ТОиР',
        )

    @classmethod
    def make_employee(cls, username, position, department, group_name):
        user = get_user_model().objects.create_user(username=username, password='test-password')
        user.groups.add(Group.objects.get(name=group_name))
        return Employee.objects.create(
            personnel_no=f'TEST-{user.pk}',
            full_name=username,
            position=position,
            department=department,
            user=user,
        )

    def login_as(self, employee_or_user):
        user = getattr(employee_or_user, 'user', employee_or_user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')

    def post(self, path, data, key=None, expected=201):
        response = self.client.post(
            '/api/v1/' + path,
            data,
            format='json',
            HTTP_IDEMPOTENCY_KEY=str(key or uuid4()),
        )
        self.assertEqual(response.status_code, expected, response.data)
        return response.json() if response.content else None

    def test_repair_request_assignment_completion_acceptance_and_history(self):
        SanitationPlan.objects.create(
            equipment=self.equipment, method_doc=self.method, frequency='После ремонта',
            approved_by=self.chief,
        )
        self.login_as(self.master)
        key = uuid4()
        request_data = {
            'equipment_id': self.equipment.pk,
            'failure_description': 'Остановка привода',
            'priority': 'high',
        }
        repair_request = self.post('repair-requests/', request_data, key)
        replay = self.post('repair-requests/', request_data, key)
        self.assertEqual(replay['id'], repair_request['id'])
        self.post(
            'repair-requests/', {**request_data, 'priority': 'urgent'}, key, expected=409,
        )
        self.assertEqual(RepairRequest.objects.count(), 1)
        self.post('downtime/', {
            'equipment_id': self.equipment.pk,
            'started_at': '2026-12-19T08:00:00Z',
            'reason': 'repair',
        }, key, expected=409)

        self.login_as(self.chief)
        work = self.post('maintenance-works/', {
            'equipment_id': self.equipment.pk,
            'work_type': 'repair',
            'executor_id': self.mechanic.pk,
            'request_id': repair_request['id'],
        })
        self.assertEqual(work['status'], 'assigned')
        history_before = self.client.get(
            f'/api/v1/equipment/{self.equipment.pk}/maintenance-history/',
        )
        self.assertEqual(history_before.status_code, 200, history_before.data)
        self.assertFalse(history_before.data['readiness']['is_ready'])

        # An executor may complete work but must not accept it.
        self.login_as(self.mechanic)
        denied_acceptance = self.client.post(
            f"/api/v1/maintenance-works/{work['id']}/acceptance/",
            {'decision': 'accept'},
            format='json',
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(denied_acceptance.status_code, 403)

        completion_data = {
            'started_at': '2026-12-19T08:00:00Z',
            'finished_at': '2026-12-19T10:30:00Z',
            'labor_hours_fact': '2.50',
            'result_description': 'Привод восстановлен',
            'act_no': 'ACT-1',
        }
        self.login_as(self.other_mechanic)
        self.post(
            f"maintenance-works/{work['id']}/complete/",
            completion_data,
            expected=403,
        )
        self.login_as(self.mechanic)
        completion_key = uuid4()
        completed = self.post(
            f"maintenance-works/{work['id']}/complete/",
            completion_data,
            completion_key,
            expected=200,
        )
        self.assertEqual(completed['status'], 'completed')
        replayed_completion = self.post(
            f"maintenance-works/{work['id']}/complete/",
            completion_data,
            completion_key,
            expected=200,
        )
        self.assertEqual(replayed_completion['id'], work['id'])

        self.login_as(self.chief)
        acceptance_key = uuid4()
        accepted = self.post(
            f"maintenance-works/{work['id']}/acceptance/",
            {'decision': 'accept'},
            acceptance_key,
            expected=200,
        )
        self.assertEqual(accepted['status'], 'accepted')
        replayed_acceptance = self.post(
            f"maintenance-works/{work['id']}/acceptance/",
            {'decision': 'accept'},
            acceptance_key,
            expected=200,
        )
        self.assertEqual(replayed_acceptance['id'], work['id'])
        self.assertEqual(RepairRequest.objects.get(pk=repair_request['id']).status, 'closed')
        event = AuditLog.objects.get(
            object_type='maintenance_work', object_id=work['id'], action='accept',
        )
        self.assertIn('maintenance.work_accepted', event.changes)
        self.assertIn('event_id', event.changes)

        history = self.client.get(f'/api/v1/equipment/{self.equipment.pk}/maintenance-history/')
        self.assertEqual(history.status_code, 200, history.data)
        self.assertFalse(history.data['readiness']['is_ready'])
        self.assertTrue(history.data['readiness']['sanitation_pending'])
        self.assertEqual(len(history.data['works']), 1)

        work_record = MaintenanceWork.objects.get(pk=work['id'])
        self.master.user.groups.add(Group.objects.get(name='П3 · Регистрация санобработки'))
        self.chief.user.groups.add(Group.objects.get(name='П3 · Санитарный контроль'))
        sanitation_data = {
            'equipment_id': self.equipment.pk,
            'maintenance_work_id': work_record.pk,
            'performed_at': work_record.finished_at.isoformat(),
            'detergent': 'Учебное средство',
            'concentration': '2%',
            'temperature': '45.00',
            'duration_min': 20,
        }
        self.login_as(self.master)
        plans = self.client.get(f'/api/v1/sanitation-plans/?equipment_id={self.equipment.pk}')
        self.assertEqual(plans.status_code, 200, plans.data)
        missing_key = self.client.post('/api/v1/sanitations/', sanitation_data, format='json')
        self.assertEqual(missing_key.status_code, 400, missing_key.data)
        sanitation_key = uuid4()
        sanitation = self.post('sanitations/', sanitation_data, sanitation_key)
        history = self.client.get(f'/api/v1/sanitations/?equipment_id={self.equipment.pk}')
        self.assertEqual(history.status_code, 200, history.data)
        self.assertEqual(len(history.data), 1)
        replay = self.post('sanitations/', sanitation_data, sanitation_key)
        self.assertEqual(replay['id'], sanitation['id'])
        self.assertEqual(sanitation['operator_id'], self.master.pk)
        self.assertEqual(sanitation['ready_status'], 'запрещено')
        self.assertEqual(Sanitation.objects.count(), 1)

        self.login_as(self.master)
        denied_check = self.client.patch(
            f"/api/v1/sanitations/{sanitation['id']}/check/",
            {'check_result': 'неудовлетворительно'}, format='json',
        )
        self.assertEqual(denied_check.status_code, 403)
        self.login_as(self.chief)
        failed_check = self.client.patch(
            f"/api/v1/sanitations/{sanitation['id']}/check/",
            {'check_result': 'неудовлетворительно'}, format='json',
        )
        self.assertEqual(failed_check.status_code, 200, failed_check.data)
        history = self.client.get(f'/api/v1/equipment/{self.equipment.pk}/maintenance-history/')
        self.assertFalse(history.data['readiness']['is_ready'])
        self.assertTrue(history.data['readiness']['sanitation_blocked'])

        self.login_as(self.master)
        recheck_data = {
            **sanitation_data,
            'performed_at': (work_record.finished_at + timedelta(hours=1)).isoformat(),
            'previous_sanitation_id': sanitation['id'],
        }
        recheck = self.post('sanitations/', recheck_data)
        self.assertEqual(Sanitation.objects.count(), 2)
        self.login_as(self.chief)
        checked = self.client.patch(
            f"/api/v1/sanitations/{recheck['id']}/check/",
            {'check_result': 'удовлетворительно'}, format='json',
        )
        self.assertEqual(checked.status_code, 200, checked.data)
        self.assertEqual(checked.data['ready_status'], 'допущено')
        history = self.client.get(f'/api/v1/equipment/{self.equipment.pk}/maintenance-history/')
        self.assertTrue(history.data['readiness']['is_ready'])

    def test_sanitation_failure_blocks_equipment_until_successful_recheck(self):
        self.master.user.groups.add(Group.objects.get(name='П3 · Регистрация санобработки'))
        self.chief.user.groups.add(Group.objects.get(name='П3 · Санитарный контроль'))
        performed_at = timezone.now() - timedelta(hours=2)
        self.login_as(self.master)
        record = self.post('sanitations/', {
            'equipment_id': self.equipment.pk,
            'performed_at': performed_at.isoformat(),
            'duration_min': 15,
        })
        self.login_as(self.chief)
        failed = self.client.patch(
            f"/api/v1/sanitations/{record['id']}/check/",
            {'check_result': 'неудовлетворительно'}, format='json',
        )
        self.assertEqual(failed.status_code, 200, failed.data)
        from .operations import equipment_readiness
        readiness = equipment_readiness(self.equipment)
        self.assertFalse(readiness['is_ready'])
        self.assertTrue(readiness['sanitation_blocked'])

        self.login_as(self.master)
        recheck = self.post('sanitations/', {
            'equipment_id': self.equipment.pk,
            'performed_at': (performed_at + timedelta(hours=1)).isoformat(),
            'duration_min': 15,
            'previous_sanitation_id': record['id'],
        })
        self.login_as(self.chief)
        passed = self.client.patch(
            f"/api/v1/sanitations/{recheck['id']}/check/",
            {'check_result': 'удовлетворительно'}, format='json',
        )
        self.assertEqual(passed.status_code, 200, passed.data)
        self.assertTrue(equipment_readiness(self.equipment)['is_ready'])

    def test_downtime_is_open_until_closed_and_duration_is_calculated(self):
        self.login_as(self.master)
        downtime = self.post('downtime/', {
            'equipment_id': self.equipment.pk,
            'started_at': '2026-12-19T08:00:00Z',
            'reason': 'repair',
        })
        self.assertIsNone(downtime['finished_at'])
        self.assertIsNone(downtime['duration_minutes'])

        self.post('downtime/', {
            'equipment_id': self.equipment.pk,
            'started_at': '2026-12-19T08:15:00Z',
            'reason': 'repair',
        }, expected=409)

        history = self.client.get(f'/api/v1/equipment/{self.equipment.pk}/maintenance-history/')
        self.assertEqual(history.status_code, 200, history.data)
        self.assertFalse(history.data['readiness']['is_ready'])

        closed = self.client.patch(
            f"/api/v1/downtime/{downtime['id']}/",
            {'finished_at': '2026-12-19T09:45:00Z'},
            format='json',
        )
        self.assertEqual(closed.status_code, 200, closed.data)
        self.assertEqual(closed.data['duration_minutes'], 105)
        history = self.client.get(f'/api/v1/equipment/{self.equipment.pk}/maintenance-history/')
        self.assertTrue(history.data['readiness']['is_ready'])

    def test_equipment_filter_validates_id(self):
        self.login_as(self.chief)
        for path in ('maintenance-norms/', 'downtime/'):
            for value in ('', 'abc', '0', str(2**63)):
                with self.subTest(path=path, value=value):
                    response = self.client.get('/api/v1/' + path, {'equipment_id': value})
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.data['code'], 'VALIDATION_ERROR')
                    self.assertEqual(response.data['details'][0]['field'], 'equipment_id')

        norm = MaintenanceNorm.objects.create(equipment=self.equipment, work_type='repair')
        url = '/api/v1/maintenance-norms/'
        self.assertEqual(self.client.get(url).data[0]['id'], norm.pk)
        self.assertEqual(self.client.get(url, {'equipment_id': self.equipment.pk + 1}).data, [])

    def test_non_measuring_equipment_cannot_be_scheduled_for_calibration(self):
        self.login_as(self.planner)
        data = {'equipment_id': self.equipment.pk, 'work_type': 'calibration'}
        error = self.post('maintenance-norms/', {**data, 'interval_days': 30}, expected=409)
        self.assertEqual(error['code'], 'INVALID_STATE')
        self.assertFalse(MaintenanceNorm.objects.exists())

        # Старая позиция графика не должна позволять назначить невыполнимую работу.
        today = timezone.localdate()
        norm = MaintenanceNorm.objects.create(equipment=self.equipment, work_type='calibration')
        schedule = PMSchedule.objects.create(
            period_start=today, period_end=today, version=1, status='approved',
        )
        item = PMScheduleItem.objects.create(
            schedule=schedule, equipment=self.equipment, norm=norm, planned_date=today, status='planned',
        )
        self.login_as(self.chief)
        error = self.post('maintenance-works/', {
            **data, 'schedule_item_id': item.pk, 'executor_id': self.kipia.pk,
        }, expected=409)
        self.assertEqual(error['code'], 'INVALID_STATE')
        self.assertFalse(MaintenanceWork.objects.filter(schedule_item=item).exists())

    def test_calibration_report_is_required_and_must_pass_before_acceptance(self):
        self.equipment.is_measuring = True
        self.equipment.calibration_interval_m = 12
        self.equipment.save(update_fields=('is_measuring', 'calibration_interval_m'))
        norm = MaintenanceNorm.objects.create(equipment=self.equipment, work_type='calibration')
        today = timezone.localdate()
        schedule = PMSchedule.objects.create(
            period_start=today.replace(day=1),
            period_end=today.replace(day=monthrange(today.year, today.month)[1]),
            version=1,
            status='approved',
        )
        item = PMScheduleItem.objects.create(
            schedule=schedule,
            equipment=self.equipment,
            norm=norm,
            planned_date=today,
            status='planned',
        )

        self.login_as(self.chief)
        work = self.post('maintenance-works/', {
            'equipment_id': self.equipment.pk,
            'work_type': 'calibration',
            'executor_id': self.kipia.pk,
            'schedule_item_id': item.pk,
        })

        self.login_as(self.kipia)
        completion_data = {
            'started_at': f'{today.isoformat()}T08:00:00Z',
            'finished_at': f'{today.isoformat()}T09:00:00Z',
            'labor_hours_fact': '1.00',
            'result_description': 'Калибровка выполнена',
            'act_no': 'ACT-CAL-1',
        }
        self.post(
            f"maintenance-works/{work['id']}/complete/",
            completion_data,
            expected=409,
        )

        report_data = {
            'report_no': 'CAL-1',
            'method_doc_id': self.method.pk,
            'calibrated_on': today.isoformat(),
            'result': 'pass',
            'error_value': '0.0100',
            'next_due_on': (today + timedelta(days=365)).isoformat(),
        }
        report_key = uuid4()
        report = self.post(
            f"maintenance-works/{work['id']}/calibration-reports/",
            report_data,
            report_key,
        )
        report_replay = self.post(
            f"maintenance-works/{work['id']}/calibration-reports/",
            report_data,
            report_key,
        )
        self.assertEqual(report_replay['id'], report['id'])
        self.assertEqual(
            self.post(
                f"maintenance-works/{work['id']}/calibration-reports/",
                report_data,
                uuid4(),
                expected=409,
            )['code'],
            'DUPLICATE_KEY',
        )

        completed = self.post(
            f"maintenance-works/{work['id']}/complete/",
            completion_data,
            expected=200,
        )
        self.assertEqual(completed['status'], 'completed')

        self.login_as(self.chief)
        accepted = self.post(
            f"maintenance-works/{work['id']}/acceptance/",
            {'decision': 'accept'},
            expected=200,
        )
        self.assertEqual(accepted['status'], 'accepted')
        item.refresh_from_db()
        self.assertEqual(item.status, 'done')

        from .operations import equipment_readiness
        self.assertFalse(equipment_readiness(self.equipment)['calibration_due'])

    def test_planned_maintenance_schedule_to_accepted_work(self):
        self.equipment.is_measuring = True
        self.equipment.calibration_interval_m = 12
        self.equipment.save(update_fields=('is_measuring', 'calibration_interval_m'))
        today = timezone.localdate()
        period_start = today.replace(day=1)
        period_end = today.replace(day=monthrange(today.year, today.month)[1])

        self.login_as(self.planner)
        norm_data = {
            'equipment_id': self.equipment.pk,
            'work_type': 'calibration',
            'interval_days': 365,
            'labor_hours': '1.50',
            'doc_id': self.method.pk,
        }
        norm_key = uuid4()
        norm = self.post('maintenance-norms/', norm_data, norm_key)
        norm_replay = self.post('maintenance-norms/', norm_data, norm_key)
        self.assertEqual(norm_replay['id'], norm['id'])
        self.assertEqual(norm['work_type'], 'calibration')

        schedule_data = {
            'period_start': period_start.isoformat(),
            'period_end': period_end.isoformat(),
            'version': 1,
        }
        schedule_key = uuid4()
        schedule = self.post('pm-schedules/', schedule_data, schedule_key)
        self.assertEqual(schedule['status'], 'draft')
        self.assertEqual(schedule['compiled_by_id'], self.planner.pk)

        item = self.post(f"pm-schedules/{schedule['id']}/items/", {
            'equipment_id': self.equipment.pk,
            'norm_id': norm['id'],
            'planned_date': today.isoformat(),
            'window_agreed': True,
        })
        self.assertEqual(item['status'], 'planned')
        self.assertEqual(item['planned_labor_hours'], '1.50')

        # A planner can prepare a schedule but cannot approve it.
        self.post(f"pm-schedules/{schedule['id']}/approve/", {}, expected=403)
        self.login_as(self.chief)
        approval_key = uuid4()
        approved = self.post(
            f"pm-schedules/{schedule['id']}/approve/", {}, approval_key, expected=200,
        )
        self.assertEqual(approved['status'], 'approved')
        self.assertEqual(approved['approved_by_id'], self.chief.pk)
        approval_replay = self.post(
            f"pm-schedules/{schedule['id']}/approve/", {}, approval_key, expected=200,
        )
        self.assertEqual(approval_replay['id'], schedule['id'])

        self.login_as(self.planner)
        items = self.client.get(f"/api/v1/pm-schedules/{schedule['id']}/items/")
        self.assertEqual(items.status_code, 200, items.data)
        self.assertEqual(len(items.data), 1)

        self.login_as(self.chief)
        work = self.post('maintenance-works/', {
            'equipment_id': self.equipment.pk,
            'work_type': 'calibration',
            'executor_id': self.kipia.pk,
            'schedule_item_id': item['id'],
        })
        self.login_as(self.kipia)
        report = self.post(
            f"maintenance-works/{work['id']}/calibration-reports/",
            {
                'report_no': 'P2-02-CAL-1',
                'method_doc_id': self.method.pk,
                'calibrated_on': today.isoformat(),
                'result': 'pass',
                'next_due_on': (today + timedelta(days=365)).isoformat(),
            },
        )
        self.assertEqual(report['work_id'], work['id'])
        completed = self.post(
            f"maintenance-works/{work['id']}/complete/",
            {
                'started_at': f'{today.isoformat()}T08:00:00Z',
                'finished_at': f'{today.isoformat()}T09:30:00Z',
                'labor_hours_fact': '1.50',
                'result_description': 'Плановая калибровка выполнена',
                'act_no': 'P2-02-ACT-1',
            },
            expected=200,
        )
        self.assertEqual(completed['status'], 'completed')
        self.login_as(self.chief)
        accepted = self.post(
            f"maintenance-works/{work['id']}/acceptance/",
            {'decision': 'accept'}, expected=200,
        )
        self.assertEqual(accepted['status'], 'accepted')
        from .models import PMScheduleItem
        item_record = PMScheduleItem.objects.get(pk=item['id'])
        self.assertEqual(item_record.status, 'done')

    def test_planned_maintenance_validation_and_access(self):
        user = get_user_model().objects.create_user(username='p2_schedule_visitor', password='test-password')
        self.login_as(user)
        response = self.client.get('/api/v1/pm-schedules/')
        self.assertEqual(response.status_code, 403)
        response = self.client.post(
            '/api/v1/maintenance-norms/', {}, format='json',
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 403)

        self.login_as(self.planner)
        self.post('maintenance-norms/', {
            'equipment_id': self.equipment.pk,
            'work_type': 'maintenance',
        }, expected=400)
        today = timezone.localdate()
        schedule = self.post('pm-schedules/', {
            'period_start': today.isoformat(),
            'period_end': today.isoformat(),
            'version': 1,
        })
        self.post(f"pm-schedules/{schedule['id']}/approve/", {}, expected=403)
        self.login_as(self.chief)
        self.post(f"pm-schedules/{schedule['id']}/approve/", {}, expected=400)

    def test_return_requires_reason_and_keeps_reason_in_audit_log(self):
        self.login_as(self.master)
        repair_request = self.post('repair-requests/', {
            'equipment_id': self.equipment.pk,
            'failure_description': 'Шум подшипника',
            'priority': 'normal',
        })
        self.login_as(self.chief)
        work = self.post('maintenance-works/', {
            'equipment_id': self.equipment.pk,
            'work_type': 'repair',
            'executor_id': self.mechanic.pk,
            'request_id': repair_request['id'],
        })
        self.login_as(self.mechanic)
        self.post(f"maintenance-works/{work['id']}/complete/", {
            'started_at': '2026-12-19T08:00:00Z',
            'finished_at': '2026-12-19T09:00:00Z',
            'labor_hours_fact': '1.00',
            'result_description': 'Работа выполнена',
            'act_no': 'ACT-RETURN',
        }, expected=200)
        self.login_as(self.chief)
        self.post(
            f"maintenance-works/{work['id']}/acceptance/",
            {'decision': 'return'},
            expected=400,
        )
        returned = self.post(f"maintenance-works/{work['id']}/acceptance/", {
            'decision': 'return',
            'reason': 'Требуется повторная регулировка',
        }, expected=200)
        self.assertEqual(returned['status'], 'returned')
        event = AuditLog.objects.get(
            object_type='maintenance_work', object_id=work['id'], action='return',
        )
        self.assertIn('Требуется повторная регулировка', event.changes)
        self.assertEqual(RepairRequest.objects.get(pk=repair_request['id']).status, 'assigned')

    def test_permissions_are_required_even_in_debug(self):
        user = get_user_model().objects.create_user(username='p2_visitor', password='test-password')
        self.login_as(user)
        response = self.client.post('/api/v1/repair-requests/', {}, format='json')
        self.assertEqual(response.status_code, 403)
        self.client.credentials()
        response = self.client.post('/api/v1/repair-requests/', {}, format='json')
        self.assertEqual(response.status_code, 401)

    def test_existing_role_groups_receive_new_permissions_without_losing_manual_ones(self):
        group = Group.objects.get(name='П2 · Выполнение ТОиР')
        complete_permission = Permission.objects.get(
            content_type__app_label='maintenance', codename='complete_maintenancework',
        )
        manual_permission = Permission.objects.get(
            content_type__app_label='core', codename='view_equipment',
        )
        group.permissions.remove(complete_permission)
        group.permissions.add(manual_permission)

        create_maintenance_roles(using='default')

        self.assertTrue(group.permissions.filter(pk=complete_permission.pk).exists())
        self.assertTrue(group.permissions.filter(pk=manual_permission.pk).exists())
        planner_group = Group.objects.get(name='П2 · Планирование ТОиР')
        self.assertTrue(planner_group.permissions.filter(
            content_type__app_label='core', codename='view_equipment',
        ).exists())
        self.assertTrue(planner_group.permissions.filter(
            content_type__app_label='maintenance', codename='add_pmschedule',
        ).exists())
        chief_group = Group.objects.get(name='П2 · Назначение и приёмка ТОиР')
        self.assertTrue(chief_group.permissions.filter(
            content_type__app_label='maintenance', codename='approve_pmschedule',
        ).exists())

    def test_audit_failure_rolls_back_repair_request(self):
        self.login_as(self.master)
        with patch('maintenance.operations.AuditLog.objects.create', side_effect=RuntimeError('audit failed')):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    '/api/v1/repair-requests/',
                    {
                        'equipment_id': self.equipment.pk,
                        'failure_description': 'Отказ насоса',
                        'priority': 'high',
                    },
                    format='json',
                    HTTP_IDEMPOTENCY_KEY=str(uuid4()),
                )
        self.assertEqual(RepairRequest.objects.count(), 0)
