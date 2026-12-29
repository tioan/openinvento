from django.apps import AppConfig


class OpenInventoConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "openinvento"
    verbose_name = "OpenInvento"

    def ready(self):
        # Registers the system check for anonymous views in modules.
        from modules import checks  # noqa: F401
        from modules.notify import register_notification_kind

        register_notification_kind("update_available", about_inventory=False)
        register_notification_kind("module_withdrawn", about_inventory=False)

        from django.db.models.signals import post_migrate, pre_migrate

        from modules import catalog

        # migrate sends these signals once for every app with models. This app has none.
        once = self.apps.get_app_config("account_auth")
        pre_migrate.connect(catalog.keep_database_copy, sender=once)
        post_migrate.connect(catalog.finish_installations, sender=once)
