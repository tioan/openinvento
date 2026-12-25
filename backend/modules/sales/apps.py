from django.apps import AppConfig


class SalesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.sales"
    label = "sales"
    verbose_name = "Sales"
    url_prefix = "sales/"

    def ready(self):
        from django.db.models.signals import post_save

        from inventory.models import Piece
        from modules.daily_jobs import register_module_daily_job
        from modules.entry_filters import register_entry_filter
        from modules.entry_uses import register_entry_uses_provider
        from modules.holds import register_holds_provider
        from modules.member_things import register_member_things
        from modules.notify import register_notification_kind
        from modules.public_offers import register_public_offers_provider
        from modules.sold import register_sold_provider

        from .entry_filter import sale_filter
        from .pieces import entry_uses, held_for_buyers, sold_pieces, update_sold_pieces
        from .public import offers_for_collections, public_things
        from .purchase_requests import delete_old_requests
        from .view_counts import delete_old_views

        post_save.connect(update_sold_pieces, sender=Piece, dispatch_uid="sales: update sold pieces")
        register_entry_filter("sales", sale_filter)
        register_holds_provider("sales", held_for_buyers)
        register_entry_uses_provider("sales", entry_uses)
        register_sold_provider("sales", sold_pieces)
        register_member_things("sales", "public_sales_page", public_things, needs_edit=True, is_public=True)
        register_notification_kind("purchase_request", module="sales")
        register_public_offers_provider("sales", offers_for_collections)
        register_module_daily_job("sales: delete old purchase requests", delete_old_requests)
        register_module_daily_job("sales: delete old numbers of views", delete_old_views)
