from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.notifications"
    label = "notifications"
    verbose_name = "Notifications outside the app"
    # Not the module's name: /api/notifications/ belongs to the notifications in the app, which have to
    # keep working while this module is disabled.
    url_prefix = "outbound-notifications/"

    def ready(self):
        from inventory.entry_events import register_entry_event_handler
        from modules.daily_jobs import register_module_daily_job
        from modules.interval_jobs import register_module_interval_job
        from modules.notify import register_notification_handler

        from .outbox import (
            delete_old_deliveries,
            enqueue_entry_event,
            enqueue_entry_events,
            enqueue_event,
        )
        from .sending import send_due_deliveries
        from .services import silence_loggers

        silence_loggers()

        register_notification_handler("notifications", enqueue_event)
        register_entry_event_handler("notifications", enqueue_entry_event, many=enqueue_entry_events)
        register_module_interval_job("notifications: send", send_due_deliveries, seconds=5)
        register_module_daily_job("notifications: delete old deliveries", delete_old_deliveries)
