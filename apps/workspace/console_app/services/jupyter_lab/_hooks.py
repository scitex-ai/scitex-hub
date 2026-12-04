"""Membership changes end JupyterLab sessions that are no longer allowed (design 5.3).

* membership deleted: every active session of that user in that project stops;
* permission lowered to read: that user's read-write sessions stop (a new
  start gives a read-only session);
* project deleted: all its active sessions stop before the rows cascade away.

Stops go through ``stop_service``, so isolated sessions are cancelled by the
host helper (the hub uid cannot scancel another uid's job). Errors are
logged and never block the membership change itself.
"""

from __future__ import annotations

import logging

from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver

from apps.infra.project_app.models import Project, ProjectMembership
from apps.workspace.console_app.models import ProjectService, WorkloadSession

from ._access import ACTIVE, SERVICE_TYPE

logger = logging.getLogger(__name__)
REVOKED = WorkloadSession.StopReason.RESTRICTED
WRITE_LEVELS = ("write", "admin")
WRITE_ROLES = ("owner", "admin")


def _stop(services) -> int:
    from ._status import stop_service

    count = 0
    for service in services:
        try:
            stop_service(service, REVOKED)
            count += 1
        except Exception:  # never block the membership change
            logger.exception(
                "JupyterLab %s: stop on access change failed", service.service_id
            )
    return count


def _active(project_id, **filters):
    return ProjectService.objects.filter(
        project_id=project_id, service_type=SERVICE_TYPE, status__in=ACTIVE, **filters
    )


@receiver(
    post_delete, sender=ProjectMembership, dispatch_uid="jupyter_stop_on_member_removed"
)
def stop_on_member_removed(sender, instance, **kwargs):
    project = Project.objects.filter(pk=instance.project_id).only("owner_id").first()
    if project is not None and project.owner_id == instance.user_id:
        return  # the owner keeps access through ownership
    _stop(_active(instance.project_id, user_id=instance.user_id))


@receiver(
    post_save, sender=ProjectMembership, dispatch_uid="jupyter_stop_rw_on_downgrade"
)
def stop_rw_on_downgrade(sender, instance, created, **kwargs):
    if created:
        return
    if instance.permission_level in WRITE_LEVELS or instance.role in WRITE_ROLES:
        return
    rw = [
        s
        for s in _active(instance.project_id, user_id=instance.user_id)
        if (s.config or {}).get("mode") == "rw"
    ]
    _stop(rw)


@receiver(pre_delete, sender=Project, dispatch_uid="jupyter_stop_on_project_deleted")
def stop_on_project_deleted(sender, instance, **kwargs):
    _stop(_active(instance.pk))
