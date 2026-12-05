#!/usr/bin/env python3
"""
Project Service Manager
Manages services (JupyterLab) running for projects.

JupyterLab runs as a SLURM job on a pinned node and is reached through the
hub proxy at ``/<owner>/<slug>/jupyter/`` (see ``services/jupyter_lab`` and
docs/PROJECT_JUPYTER.md). The other service types (TensorBoard, MLflow,
Streamlit) ran under nested Apptainer inside the web container, which was
removed as a security fix; they are refused until they have a SLURM launcher.
A row is never marked ``running`` because a process was spawned: status comes
from ``jupyter_lab.refresh_status`` (SLURM state + health probe).
"""

import logging
from datetime import timedelta
from typing import Any, Dict, Optional

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.workspace.console_app.models import ProjectService, WorkloadSession

from . import jupyter_lab

logger = logging.getLogger(__name__)

#: Types that have a working launcher; reported by the service-types API.
AVAILABLE_SERVICE_TYPES = (jupyter_lab.SERVICE_TYPE,)
#: Types that used nested Apptainer in the web container (removed).
RETIRED_SERVICE_TYPES = ("tensorboard", "mlflow", "streamlit")


class ProjectServiceManager:
    """Manage services for projects with security and resource management."""

    def __init__(self, as_root: Optional[bool] = None):
        # None: decide from the process (root broker submits --uid/--gid).
        self.as_root = as_root

    def start_service(
        self, user, project, service_type: str, config: Optional[Dict[str, Any]] = None
    ) -> ProjectService:
        """Start (or return the active) service of ``service_type``.

        Raises:
            PermissionDenied: the user is not the owner or a member
            ValidationError: unknown/unavailable type, not configured,
                limit reached, or SLURM refused the job
        """
        if not self._has_project_access(user, project):
            raise PermissionDenied("You don't have access to this project")
        if service_type in RETIRED_SERVICE_TYPES:
            raise ValidationError(
                f"Service not available: {service_type} has no SLURM launcher yet"
            )
        if service_type not in AVAILABLE_SERVICE_TYPES:
            raise ValidationError(f"Invalid service type: {service_type}")
        # The terminal is a workload of the same isolated session: the same
        # JupyterLab with no kernels, landing on a terminal (operator 1A).
        # Checked before the spend gate: an invalid request has no side effect.
        workload = (config or {}).get("workload", "jupyter")
        if workload not in jupyter_lab.WORKLOADS:
            raise ValidationError(f"Invalid workload: {workload}")
        # New interactive compute: spend standing + CPU-hour caps. Raises
        # gate.Refused, which the view returns as the shared refusal JSON.
        from apps.infra.spend_app.services import gate

        gate.require_compute(user)
        return jupyter_lab.start_jupyter(
            user, project, as_root=self.as_root, workload=workload
        )

    def refresh_status(self, service) -> str:
        return jupyter_lab.refresh_status(service)

    def stop_service(self, user, service_id: str) -> bool:
        """``scancel`` the service's job and mark it stopped.

        Returns False when no such service exists.
        Raises PermissionDenied when the user is not the owner or a member.
        """
        service = ProjectService.objects.filter(service_id=service_id).first()
        if service is None:
            return False
        if not self._has_project_access(user, service.project):
            raise PermissionDenied("You don't have access to this service")
        # Each member runs their own session: only its user or the project
        # owner may stop it.
        if service.user_id != user.pk and service.project.owner_id != user.pk:
            raise PermissionDenied("You don't have access to this service")
        jupyter_lab.stop_service(service, WorkloadSession.StopReason.USER)
        return True

    def cleanup_idle_services(self, idle_hours: int = 4) -> int:
        """Retry unconfirmed cancels, then stop services idle for ``idle_hours``.

        Returns the number of idle services stopped. Runs from the beat task
        ``jupyter_service_maintenance``.
        """
        from .jupyter_lab._status import retry_pending_cancels

        retry_pending_cancels()
        cutoff_time = timezone.now() - timedelta(hours=idle_hours)
        idle_services = ProjectService.objects.filter(
            status__in=["starting", "running"], last_accessed__lt=cutoff_time
        )
        count = 0
        for service in idle_services:
            try:
                jupyter_lab.stop_service(service, WorkloadSession.StopReason.IDLE)
                count += 1
            except Exception:
                logger.exception("Error cleaning up service %s", service.service_id)
        return count

    def _has_project_access(self, user, project) -> bool:
        """Owner or member of the project."""
        return jupyter_lab.has_project_access(user, project)
