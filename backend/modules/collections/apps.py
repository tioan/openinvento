from django.apps import AppConfig


class CollectionsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.collections"
    label = "collections"
    verbose_name = "Collections"
    url_prefix = "collections/"

    def ready(self):
        from django.db.models.signals import m2m_changed, post_delete

        from inventory.models import InventoryEntry, Tag

        from .rules import on_tag_deleted, on_tags_changed

        m2m_changed.connect(on_tags_changed, sender=InventoryEntry.tags.through, dispatch_uid="collections_tags_changed")
        post_delete.connect(on_tag_deleted, sender=Tag, dispatch_uid="collections_tag_deleted")
