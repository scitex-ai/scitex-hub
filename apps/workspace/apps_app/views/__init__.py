"""Apps views package."""

from .api import (
    api_dock,
    api_fork,
    api_install,
    api_launcher_display,
    api_list_public,
    api_open_with,
    api_reorder,
    api_review,
    api_star,
    api_toggle,
    api_uninstall,
    api_unstar,
    api_update_config,
)
from .api_dev import (
    api_dev_app_url,
    api_dev_install,
    api_dev_reinstall,
    api_dev_uninstall,
    api_submit_dev_app,
)
from .api_registry import api_registry_webhook, api_submit_jwt
from .api_submission import api_review_submission, api_submit_for_review
from .launcher import api_pin, launcher, launcher_context
from .pages import browse, build_apps_context, detail, my_modules, review_queue

__all__ = [
    "api_pin",
    "launcher",
    "launcher_context",
    "browse",
    "build_apps_context",
    "detail",
    "my_modules",
    "api_install",
    "api_launcher_display",
    "api_uninstall",
    "api_toggle",
    "api_star",
    "api_unstar",
    "api_review",
    "api_reorder",
    "api_dock",
    "api_submit_for_review",
    "api_review_submission",
    "api_update_config",
    "api_fork",
    "api_list_public",
    "api_open_with",
    "api_submit_jwt",
    "api_registry_webhook",
    "api_dev_app_url",
    "api_dev_install",
    "api_dev_reinstall",
    "api_dev_uninstall",
    "api_submit_dev_app",
    "review_queue",
]
