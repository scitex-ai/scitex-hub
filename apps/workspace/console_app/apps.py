from django.apps import AppConfig


class ConsoleAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.workspace.console_app"
    verbose_name = "Console"

    def ready(self):
        # Membership/project changes stop JupyterLab sessions that lost access.
        from .services.jupyter_lab import _hooks  # noqa: F401

        # Startup report of compute uids that collide with host accounts.
        from . import uid_checks  # noqa: F401
