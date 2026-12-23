from django.apps import AppConfig


class PublicPageConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.publicpage"
    label = "publicpage"
    verbose_name = "Public page"
    url_prefix = "publicpage/"

    def ready(self):
        from modules.notify import register_notification_kind

        register_notification_kind("publicpage", module="publicpage")
