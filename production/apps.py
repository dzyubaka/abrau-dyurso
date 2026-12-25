from django.apps import AppConfig
from django.db.models.signals import post_migrate


class ProductionConfig(AppConfig):
    name = 'production'
    verbose_name = 'Переработка и брожение'

    def ready(self):
        from .roles import create_production_roles

        post_migrate.connect(create_production_roles)
