from django.apps import AppConfig


class LoansConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.loans"
    label = "loans"
    verbose_name = "Loans"
    url_prefix = "loans/"

    def ready(self):
        from modules.entry_filters import register_entry_filter

        from .entry_filter import loan_filter

        register_entry_filter("loans", loan_filter)
