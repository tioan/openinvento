from django.apps import AppConfig


class CollectionsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.collections"
    label = "collections"
    verbose_name = "Collections"
    url_prefix = "collections/"

    def ready(self):
        from modules.daily_jobs import register_module_daily_job
        from modules.entry_filters import register_entry_filter
        from modules.notify import register_notification_kind
        from modules.public_groups import register_public_groups_provider

        from .entry_filter import collection_filter
        from .groups import public_collections
        from .loan_requests import delete_old_requests

        register_entry_filter("collections", collection_filter)
        register_module_daily_job("collections: delete old loan requests", delete_old_requests)
        register_notification_kind("loan_request", module="collections")
        register_public_groups_provider("collections", public_collections)
