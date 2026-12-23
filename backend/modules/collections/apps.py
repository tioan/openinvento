from django.apps import AppConfig


class CollectionsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.collections"
    label = "collections"
    verbose_name = "Collections"
    url_prefix = "collections/"

    def ready(self):
        from modules.entry_filters import register_entry_filter

        from .entry_filter import collection_filter

        register_entry_filter("collections", collection_filter)
