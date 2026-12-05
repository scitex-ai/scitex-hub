"""Membership changes end JupyterLab sessions that are no longer allowed (design 5.3).

* membership deleted: every active session of that user in that project stops;
* permission lowered to read: that user's read-write sessions stop (a new
  start gives a read-only session);
* project deleted: all its active sessions stop before the rows cascade away.

Stops go through ``stop_service``, so isolated sessions are cancelled by the
host helper (the hub uid cannot scancel another uid's job). A cancel that
cannot be confirmed leaves the row ``stopping`` (retried, CRITICAL alarm)
and never blocks the membership change itself.

Also (review M5): deleting a session row (for example through a user-delete
cascade) cancels its job first and is REFUSED if that cannot be confirmed;
an ownership transfer stops the previous owner's sessions.
"""

from __future__ import annotations

import logging

from django.contrib.auth.signals import user_logged_out
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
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


# -- review M5: account deletion and ownership transfer --------------------------


class JupyterCancelUnconfirmed(Exception):
    """A running JupyterLab job could not be cancelled; the deletion is refused."""


@receiver(
    pre_delete, sender=ProjectService, dispatch_uid="jupyter_cancel_before_row_delete"
)
def cancel_before_row_delete(sender, instance, **kwargs):
    """Every path that deletes a session row (user delete cascade, project
    delete, admin) cancels its job first. If the cancel cannot be confirmed,
    the deletion is refused: a job must never outlive the row that tracks it."""
    from ._isolation import is_isolated_row
    from ._status import STOPPING, _cancel

    if instance.status not in (*ACTIVE, STOPPING) or not is_isolated_row(instance):
        return
    if not (instance.config or {}).get("slurm_job_id"):
        return  # never submitted (e.g. the launcher's failed-submit cleanup)
    if not _cancel(instance):
        raise JupyterCancelUnconfirmed(
            f"JupyterLab session {instance.service_id} could not be cancelled; "
            "deletion refused (retry when the host helper is reachable)"
        )


@receiver(pre_save, sender=Project, dispatch_uid="jupyter_remember_owner")
def remember_owner(sender, instance, **kwargs):
    instance._jupyter_prev_owner_id = (
        Project.objects.filter(pk=instance.pk)
        .values_list("owner_id", flat=True)
        .first()
        if instance.pk
        else None
    )


@receiver(post_save, sender=Project, dispatch_uid="jupyter_stop_on_owner_transfer")
def stop_on_owner_transfer(sender, instance, created, **kwargs):
    prev = getattr(instance, "_jupyter_prev_owner_id", None)
    if created or prev is None or prev == instance.owner_id:
        return
    _stop(_active(instance.pk, user_id=prev))


# -- review L6: logout revokes notebook cookies -----------------------------------


@receiver(user_logged_out, dispatch_uid="jupyter_bump_cookie_gen_on_logout")
def bump_cookie_gen_on_logout(sender, request, user, **kwargs):
    """Every notebook cookie of this user stops working (the gateway compares
    the cookie's generation with the row's)."""
    if user is None or user.pk is None:
        # Account deletion logs the user out after the row is gone; its
        # sessions were already cancelled by the deletion hooks (review M5).
        return
    from ._row import update_service

    for service in ProjectService.objects.filter(user=user, status__in=ACTIVE):
        # Incremented under the row lock, never a stale whole-config save (review N1).
        update_service(service, bump=["cookie_gen"])
