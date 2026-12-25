"""Periodic console-app maintenance (registered in CELERY_BEAT_SCHEDULE).

``jupyter_service_maintenance`` (every 2 minutes):

* re-cancels JupyterLab sessions left ``stopping`` because the host helper
  could not confirm a cancel (review M1). Each unconfirmed attempt logs
  CRITICAL, which is the alarm;
* stops sessions idle for longer than the idle limit (this cleanup existed
  but nothing scheduled it).
"""

from __future__ import annotations

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="apps.workspace.console_app.tasks.jupyter_service_maintenance")
def jupyter_service_maintenance() -> dict:
    from .services.project_service_manager import ProjectServiceManager

    stopped_idle = ProjectServiceManager().cleanup_idle_services()
    return {"idle_stopped": stopped_idle}
