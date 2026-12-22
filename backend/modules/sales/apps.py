from django.apps import AppConfig


class SalesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.sales"
    label = "sales"
    verbose_name = "Sales"
    url_prefix = "sales/"

    def ready(self):
        from modules.holds import register_holds_provider

        from .pieces import held_for_buyers

        register_holds_provider("sales", held_for_buyers)
