from django.apps import AppConfig
from django.db.models.signals import post_migrate


class CoreConfig(AppConfig):
    name = 'core'
    verbose_name = 'Общие данные'

    def ready(self):
        from .roles import create_roles

        post_migrate.connect(create_roles, sender=self)
