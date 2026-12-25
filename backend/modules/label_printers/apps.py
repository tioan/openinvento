from django.apps import AppConfig


class LabelPrintersConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "modules.label_printers"
    label = "label_printers"
    verbose_name = "Label printers"
    url_prefix = "label-printers/"

    def ready(self):
        from modules.daily_jobs import register_module_daily_job
        from modules.interval_jobs import register_module_interval_job

        from .queue import delete_old_jobs, print_due_jobs

        register_module_interval_job("label_printers: print", print_due_jobs, seconds=2)
        register_module_daily_job("label_printers: delete old jobs", delete_old_jobs)
