from django.apps import AppConfig


class PurchasesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.purchases"
    label = "purchases"
    verbose_name = "Purchases"
    url_prefix = "purchases/"

    def ready(self):
        from modules.costs import register_costs_provider

        from . import signals  # noqa: F401 - registers the receivers
        from .prices import answer_costs, can_see

        register_costs_provider("purchases", answer_costs, can_see)
