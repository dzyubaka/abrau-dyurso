from django.contrib import admin

from . import models

admin.site.register([
    models.TechCard,
    models.TechCardMaterial,
    models.ProcessingCard,
    models.ProcessOperation,
    models.MaterialUsage,
])
