from django.apps import AppConfig
from django.db.models.signals import post_migrate


class StorageConfig(AppConfig):
    name = 'storage'
    verbose_name = 'Хранение'

    def ready(self):
        from .roles import create_storage_roles

        post_migrate.connect(create_storage_roles, sender=self)
