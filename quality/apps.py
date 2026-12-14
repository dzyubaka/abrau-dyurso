from django.apps import AppConfig
from django.db.models.signals import post_migrate


class QualityConfig(AppConfig):
    name = 'quality'
    verbose_name = 'Контроль качества и безопасность'

    def ready(self):
        from .roles import create_quality_roles

        post_migrate.connect(create_quality_roles, sender=self)
