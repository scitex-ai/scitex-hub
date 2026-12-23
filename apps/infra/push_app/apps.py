from django.apps import AppConfig


class PushAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.infra.push_app"
    verbose_name = "Notifications on devices"
