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
        from modules.notify import register_notification_kind
        from modules.public_offers import register_public_offers_provider

        from .pieces import held_for_buyers
        from .public import offers_for_collections
        from .purchase_requests import delete_old_requests
        from .view_counts import delete_old_views

        register_holds_provider("sales", held_for_buyers)
        register_notification_kind("purchase_request", module="sales")
        register_public_offers_provider("sales", offers_for_collections)
        register_module_daily_job("sales: delete old purchase requests", delete_old_requests)
        register_module_daily_job("sales: delete old numbers of views", delete_old_views)
