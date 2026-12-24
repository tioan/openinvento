from django.apps import AppConfig


class PublicPageConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.publicpage"
    label = "publicpage"
    verbose_name = "Public page"
    url_prefix = "publicpage/"

    def ready(self):
        from modules.member_things import register_member_things
        from modules.notify import register_notification_kind

        from .things import public_things

        register_member_things("publicpage", "public_page", public_things, needs_edit=False, is_public=True)
        register_notification_kind("publicpage", module="publicpage")
