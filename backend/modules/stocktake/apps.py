from django.apps import AppConfig


class StocktakeConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.stocktake"
    label = "stocktake"
    verbose_name = "Stocktake"
    url_prefix = "stocktake/"

    def ready(self):
        from modules.daily_jobs import register_module_daily_job
        from modules.entry_filters import register_entry_filter
        from modules.notify import register_notification_kind

        from .checks import check_filter
        from .reminders import KIND, send_reminders

        register_entry_filter("stocktake", check_filter)
        register_notification_kind(KIND, module="stocktake")
        register_module_daily_job("stocktake: reminders", send_reminders)
