"""What the people who manage a project do to it: publish, delete, and the record.

The one place for these acts, whether they come from the settings, the delete
page or the Web API. Who may do them is ``Project.can_manage``. Each act is
recorded with who did it (``GuestAccessEvent``, the project's audit trail), and
the owner is told by mail when somebody else published, hid or deleted the
project.
"""

from __future__ import annotations

from django.db import transaction
from django.utils.translation import gettext as _

from apps.infra.project_app.models import GuestAccessEvent, Project

from .guest_access._lifecycle import redact_path

VISIBILITY = "visibility_changed"
DELETED = "project_deleted"


class ActRefused(Exception):
    """An act that was not done; ``message`` is safe to show."""

    def __init__(self, status: int, message: str, code: str = "refused"):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


def handle(project) -> str:
    return f"{project.owner.username}/{project.slug}"


def record(action: str, project, by, *, request=None, invite=None, **detail):
    """Append one line to the project's audit trail; returns it.

    It names the project and the person in words too: the line stays when the
    project or the account is gone.
    """
    return GuestAccessEvent.objects.create(
        user=by,
        project=project,
        invite=invite,
        action=action,
        method=(request.method if request is not None else "")[:10],
        path=redact_path(request.path if request is not None else "")[:500],
        detail={"project": handle(project), "by": by.username, **detail},
    )


def _must_manage(project, by) -> None:
    if not project.can_manage(by):
        raise ActRefused(
            403, _("Only who manages the project may do this."), "owner_only"
        )


def _tell_owner(project, by, event) -> None:
    """The owner reads of it when somebody else did it."""
    if by.pk == project.owner_id:
        return
    from ..tasks.act_tasks import tell_owner_of_act
    from .key_mail import in_background

    in_background(tell_owner_of_act, event.pk, project.owner_id)


def change_visibility(project, visibility: str, by, *, request=None) -> bool:
    """Publish or hide *project*; whether anything changed.

    ``ValidationError`` when the check before publishing stops it
    (``publish_check``, run by ``Project.save`` for everybody alike).
    """
    _must_manage(project, by)
    if visibility not in dict(Project.VISIBILITY_CHOICES):
        raise ActRefused(400, _("Choose public or private."), "invalid")
    if visibility == project.visibility:
        return False
    if project.is_home:
        raise ActRefused(422, _("The home project stays private."), "project_protected")
    project.visibility = visibility
    # Not in one transaction with the record: a stopped publication keeps the
    # places of the keys it found.
    project.save(update_fields=["visibility", "updated_at"])
    event = record(VISIBILITY, project, by, request=request, visibility=visibility)
    _tell_owner(project, by, event)
    return True


def names_project(project, typed: str) -> bool:
    """Whether *typed* is the confirmation of the pages: ``owner/project``."""
    owner = project.owner.username
    return typed.strip() in {f"{owner}/{project.slug}", f"{owner}/{project.name}"}


def delete_project(project, by, *, request=None) -> None:
    """Delete *project* for good; the caller has asked for the typed name.

    Its running notebooks are stopped first; when one cannot be stopped,
    nothing is deleted.
    """
    from apps.workspace.console_app.services.jupyter_lab._hooks import (
        JupyterCancelUnconfirmed,
    )

    _must_manage(project, by)
    if project.is_home:
        raise ActRefused(
            422, _("The home project cannot be deleted."), "project_protected"
        )
    try:
        with transaction.atomic():
            # Before the deletion: that one also removes the Git repository,
            # which no rollback brings back.
            event = record(
                DELETED,
                project,
                by,
                request=request,
                project_id=project.pk,
                name=project.name,
            )
            _tell_owner(project, by, event)
            project.delete()
    except JupyterCancelUnconfirmed:
        raise ActRefused(
            409,
            _(
                "A running notebook could not be stopped, so nothing was deleted. "
                "Try again."
            ),
            "still_running",
        ) from None


# EOF
