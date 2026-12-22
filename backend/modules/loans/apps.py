from django.apps import AppConfig


class LoansConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.loans"
    label = "loans"
    verbose_name = "Loans"
    url_prefix = "loans/"

    def ready(self):
        from modules.availability import register_availability_provider
        from modules.lending import register_lending_provider

        from . import lending_provider
        from .availability_provider import loan_availability

        register_availability_provider("loans", loan_availability)
        register_lending_provider("loans", lending_provider)
