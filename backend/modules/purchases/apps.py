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
        from modules.export_columns import register_export_columns
        from modules.losses import register_losses_provider
        from modules.member_things import register_member_things
        from modules.more_metrics import register_metrics

        from . import signals  # noqa: F401 - registers the receivers
        from .access import owned_things
        from .entry_filter import purchase_filter
        from .exports import COLUMNS, entry_columns, gauges
        from .losses import may_record, recording
        from .prices import answer_costs, can_see

        register_costs_provider("purchases", answer_costs, can_see)
        register_entry_filter("purchases", purchase_filter)
        register_export_columns("purchases", COLUMNS, entry_columns)
        register_losses_provider("purchases", may_record, recording)
        register_member_things("purchases", "purchases", owned_things, needs_edit=True, is_public=False)
        register_metrics("purchases", gauges)
