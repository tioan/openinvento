from django.apps import AppConfig


class PurchasesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.purchases"
    label = "purchases"
    verbose_name = "Purchases"
    url_prefix = "purchases/"

    def ready(self):
        from modules.costs import register_costs_provider
        from modules.entry_filters import register_entry_filter

        from . import signals  # noqa: F401 - registers the receivers
        from .entry_filter import purchase_filter
        from .prices import answer_costs, can_see

        register_costs_provider("purchases", answer_costs, can_see)
        register_entry_filter("purchases", purchase_filter)
