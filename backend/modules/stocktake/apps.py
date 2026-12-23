from django.apps import AppConfig


class StocktakeConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.stocktake"
    label = "stocktake"
    verbose_name = "Stocktake"
    url_prefix = "stocktake/"
