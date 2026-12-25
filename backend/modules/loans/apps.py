from django.apps import AppConfig


class LoansConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.loans"
    label = "loans"
    verbose_name = "Loans"
    url_prefix = "loans/"

    def ready(self):
        from modules.availability import register_availability_provider
        from modules.daily_jobs import register_module_daily_job
        from modules.entry_filters import register_entry_filter
        from modules.entry_uses import register_entry_uses_provider
        from modules.last_use import register_last_use_provider
        from modules.lending import register_lending_provider
        from modules.lent import register_lent_provider
        from modules.member_things import register_member_things
        from modules.notify import register_notification_kind

        from . import lending_provider
        from .access import open_loans
        from .availability_provider import loan_availability, loaned_pieces
        from .entry_filter import kit_filter, loan_filter, reservation_filter
        from .entry_uses import uses
        from .last_use_provider import last_loans
        from .member_requests import delete_old_requests
        from .reminders import reminder_time, send_reminders

        register_availability_provider("loans", loan_availability)
        for entry_filter in (loan_filter, reservation_filter, kit_filter):
            register_entry_filter("loans", entry_filter)
        register_lending_provider("loans", lending_provider)
        register_member_things("loans", "open_loan", open_loans, needs_edit=False, is_public=False)
        register_lent_provider("loans", loaned_pieces)
        register_last_use_provider("loans", last_loans)
        register_entry_uses_provider("loans", uses)
        register_notification_kind("reservation_start", module="loans")
        register_notification_kind("loan_due", module="loans")
        register_notification_kind("loan_overdue", module="loans")
        register_notification_kind("loan_returned", module="loans")
        register_notification_kind("reservation_cancelled", module="loans")
        register_notification_kind("reservation_requested", module="loans")
        register_notification_kind("reservation_request_decided", module="loans")
        register_notification_kind("loan_handed_out", module="loans")
        register_module_daily_job("loans: reminders", send_reminders, reminder_time())
        register_module_daily_job("loans: old requests", delete_old_requests)
