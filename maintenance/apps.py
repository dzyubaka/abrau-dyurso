from django.apps import AppConfig
from django.db.models.signals import post_migrate


class MaintenanceConfig(AppConfig):
    name = 'maintenance'
    verbose_name = 'ТОиР'

    def ready(self):
        from .roles import create_maintenance_roles

        post_migrate.connect(create_maintenance_roles, sender=self)
