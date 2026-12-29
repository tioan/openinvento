from django.apps import AppConfig


class CollectionsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.collections"
    label = "collections"
    verbose_name = "Collections"
    url_prefix = "collections/"

    def ready(self):
        from django.db.models.signals import m2m_changed, post_delete

        from inventory.entry_events import register_entry_event_handler
        from inventory.models import InventoryEntry, Tag
        from modules.daily_jobs import register_module_daily_job
        from modules.entry_filters import register_entry_filter
        from modules.member_things import register_member_things
        from modules.notify import register_notification_kind
        from modules.public_groups import register_public_groups_provider

        from .entry_filter import collection_filter
        from .groups import public_collections, public_things
        from .loan_requests import delete_old_requests
        from .moved import on_entry_event, on_entry_events
        from .rules import on_tag_deleted, on_tags_changed

        register_entry_filter("collections", collection_filter)
        register_entry_event_handler("collections", on_entry_event, many=on_entry_events)
        register_module_daily_job("collections: delete old loan requests", delete_old_requests)
        register_notification_kind("loan_request", module="collections")
        register_member_things("collections", "public_collection", public_things, needs_edit=True, is_public=True)
        register_public_groups_provider("collections", public_collections)
        m2m_changed.connect(on_tags_changed, sender=InventoryEntry.tags.through, dispatch_uid="collections_tags_changed")
        post_delete.connect(on_tag_deleted, sender=Tag, dispatch_uid="collections_tag_deleted")
