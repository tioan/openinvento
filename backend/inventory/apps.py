from django.apps import AppConfig


class inventoryConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'inventory'

    def ready(self):
        from modules.notify import register_notification_kind

        from . import entry_events, history

        entry_events.connect()
        history.connect()
        register_notification_kind("low_stock")
        register_notification_kind("date_reminder")
