from django.apps import AppConfig


class EpaperDisplaysConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.epaper_displays"
    label = "epaper_displays"
    verbose_name = "E-paper displays"
    url_prefix = "epaper-displays/"

    def ready(self):
        from . import signals  # noqa: F401  (registers the receivers)
