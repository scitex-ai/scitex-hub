"""The virus scan of project files, as a periodic task."""

from celery import shared_task
from django.conf import settings


@shared_task(
    name="apps.infra.project_app.tasks.scan_project_files",
    soft_time_limit=540,
    time_limit=590,
)
def scan_project_files():
    """Scan new and changed project files (``services.file_scan``), if switched on."""
    if not settings.SCITEX_HUB_FILE_SCAN_ENABLED:
        return {"state": "off"}
    from apps.infra.project_app.services.file_scan import sweep

    return sweep()


# EOF
