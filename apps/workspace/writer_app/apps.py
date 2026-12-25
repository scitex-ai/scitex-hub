from django.apps import AppConfig


class WriterAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.workspace.writer_app"
    verbose_name = "Writer"

    def ready(self):
        from .services.writer.spare_slots import name_only_what_may_work

        name_only_what_may_work()
