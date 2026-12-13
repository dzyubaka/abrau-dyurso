from django.contrib import admin

from . import models

admin.site.register([
    models.StorageLocation,
    models.StockOperation,
    models.StorageCheck,
])
