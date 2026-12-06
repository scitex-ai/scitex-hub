from django.apps import AppConfig


class ErrorsAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.infra.errors_app"
    verbose_name = "Error aggregation"
