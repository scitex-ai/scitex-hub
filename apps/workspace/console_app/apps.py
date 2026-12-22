from django.apps import AppConfig


class ConsoleAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.workspace.console_app"
    verbose_name = "Console"

    def ready(self):
        # A root Hub writes into data folders a compute uid uses through their
        # group (services/user_data_access): what it writes is group-writable.
        from .services.user_data_access import apply_hub_umask

        apply_hub_umask()

        # Membership/project changes stop JupyterLab sessions that lost access.
        # Deployment check: no /path/to placeholders for compute (#1224).
        # Startup report of compute uids that collide with host accounts.
        from . import (
            checks,  # noqa: F401
            uid_checks,  # noqa: F401
        )
        from .services.jupyter_lab import _hooks  # noqa: F401
