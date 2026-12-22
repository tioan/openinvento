from django.apps import AppConfig


class SalesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.sales"
    label = "sales"
    verbose_name = "Sales"
    url_prefix = "sales/"

    def ready(self):
        from modules.daily_jobs import register_module_daily_job
        from modules.holds import register_holds_provider

        from .pieces import held_for_buyers
        from .purchase_requests import delete_old_requests

        register_holds_provider("sales", held_for_buyers)
        register_module_daily_job("sales: delete old purchase requests", delete_old_requests)
