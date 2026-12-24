"""The role of somebody who is in a project already: what it allows, and changing it.

Which level a role gives is ``ProjectMembership.LEVEL_OF_ROLE`` and nowhere
else. Who manages the project (``Project.can_manage``) changes roles and removes
people. Never the owner; and somebody else who manages only by the owner, though
everybody who manages may step down or leave. A guest never gets to manage.
"""

from __future__ import annotations

from django.db import transaction
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, pgettext_lazy

from apps.infra.project_app.models import (
    GuestInvite,
    ProjectInvitation,
    ProjectMembership,
)
from apps.infra.project_app.models.repository.project import active_membership_q

from . import guest_access
from .project_acts import record

#: role, its name, what it may do. Each sentence is true of ``Project.can_*``
#: and of the gate for guests, so a new right belongs here too.
_WORDS = (
    (
        "viewer",
        pgettext_lazy("permission", "View"),
        gettext_lazy("looks at the project and its files."),
    ),
    (
        "commenter",
        pgettext_lazy("permission", "Comment"),
        gettext_lazy("also writes issues, comments and reviews."),
    ),
    (
        "collaborator",
        pgettext_lazy("permission", "Edit"),
        gettext_lazy("also changes files, runs apps and uses the AI."),
    ),
    (
        "admin",
        pgettext_lazy("permission", "Manage"),
        gettext_lazy(
            "also invites people, changes roles, publishes and deletes the project."
        ),
    ),
)
#: The gate keeps guests from the apps and the AI.
_GUEST_EDITS = gettext_lazy(
    "also changes files, the text of the paper too, as a LaTeX file. Writer, the "
    "other apps and the AI are not open to a guest account."
)

MEMBER_ROLES = tuple(
    {"value": value, "name": name, "does": does} for value, name, does in _WORDS
)
GUEST_ROLES = tuple(
    {**role, "does": _GUEST_EDITS} if role["value"] == "collaborator" else role
    for role in MEMBER_ROLES
    if role["value"] in GuestInvite.MEMBER_ROLE.values()
)
_NAMES = {role["value"]: role["name"] for role in MEMBER_ROLES}


class RoleRefused(Exception):
    """A change that was not made; ``message`` is safe to show."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def role_of(membership) -> str:
    """The role whose rights the member has. The level decides, not the name."""
    for role, level in ProjectMembership.LEVEL_OF_ROLE.items():
        if level == membership.permission_level:
            return role
    return "viewer"


def is_guest_member(membership) -> bool:
    """Whether somebody came as a guest: with an end date, or a guest account."""
    return membership.expires_at is not None or guest_access.is_guest(membership.user)


def may_touch(membership, by) -> bool:
    """Whether *by*, who manages the project, may change or remove this member."""
    owner_id = membership.project.owner_id
    if membership.user_id == owner_id:
        return False
    if by.pk in (owner_id, membership.user_id):
        return True
    return membership.permission_level != "admin" or is_guest_member(membership)


def _locked(project, member_id: str, by):
    """The member's row, locked, when *by* may touch it; else ``RoleRefused``."""
    if not project.can_manage(by):
        raise RoleRefused(403, _("Only who manages the project may do this."))
    membership = (
        ProjectMembership.objects.select_for_update(of=("self",))
        .select_related("user", "project")
        .filter(active_membership_q(), project=project, pk=member_id)
        .first()
        if member_id.isdecimal()
        else None
    )
    if membership is None:
        raise RoleRefused(404, _("This person is not a member of the project."))
    if membership.user_id == project.owner_id:
        raise RoleRefused(403, _("The owner's role cannot be changed."))
    if not may_touch(membership, by):
        raise RoleRefused(
            403, _("Only the owner may change or remove somebody who manages.")
        )
    return membership


def _checked(membership, role: str) -> None:
    if role not in _NAMES:
        raise RoleRefused(400, _("This role does not exist."))
    if role == "admin" and is_guest_member(membership):
        raise RoleRefused(403, _("A guest cannot manage a project."))


def change_role(project, member_id: str, role: str, by, *, request=None):
    """Give a member another role; returns the membership, or ``RoleRefused``.

    Saved through the model, so whoever listens to memberships (running
    notebooks end when somebody may no longer edit) hears of it. The end date
    of a guest stays as it is.
    """
    with transaction.atomic():
        membership = _locked(project, member_id, by)
        _checked(membership, role)
        before = role_of(membership)
        membership.role = role
        membership.permission_level = ProjectMembership.LEVEL_OF_ROLE[role]
        membership.save(update_fields=["role", "permission_level"])
        invite = _show_on_invite(membership)
        record(
            "role_changed",
            project,
            by,
            request=request,
            invite=invite,
            member=membership.user.username,
            before=before,
            role=role,
        )
    return membership


def remove_member(project, member_id: str, by, *, request=None):
    """End somebody's access, or one's own; returns who it was."""
    with transaction.atomic():
        membership = _locked(project, member_id, by)
        user = membership.user
        for invite in GuestInvite.objects.filter(
            project=project, accepted_by=user, status=GuestInvite.STATUS_ACCEPTED
        ):
            guest_access.revoke_invite(invite, by, request=request)
        ProjectMembership.objects.filter(pk=membership.pk).delete()
        # The answered invitation would stand in the way of a new one.
        ProjectInvitation.objects.filter(project=project, invited_user=user).delete()
        record(
            "member_left" if user == by else "member_removed",
            project,
            by,
            request=request,
            member=user.username,
        )
    return user


def cancel_invitation(project, invitation_id: str, by, *, request=None):
    """Take back an invitation nobody has answered; ``None`` when there is none."""
    if not project.can_manage(by):
        raise RoleRefused(403, _("Only who manages the project may do this."))
    if not invitation_id.isdecimal():
        return None
    with transaction.atomic():
        invitation = (
            ProjectInvitation.objects.select_for_update(of=("self",))
            .select_related("invited_user")
            .filter(project=project, status="pending", pk=invitation_id)
            .first()
        )
        if invitation is None:
            return None
        name = invitation.invited_user.username
        invitation.delete()
        record("invitation_cancelled", project, by, request=request, member=name)
    return name


def _show_on_invite(membership):
    """The invite a guest came by names the role they have now."""
    invite = GuestInvite.objects.filter(
        project=membership.project,
        accepted_by=membership.user,
        status=GuestInvite.STATUS_ACCEPTED,
    ).first()
    for name, role in GuestInvite.MEMBER_ROLE.items():
        if invite is not None and role == membership.role:
            invite.role = name
            invite.save(update_fields=["role"])
    return invite


def saved_words(membership) -> str:
    return _("Saved. %(who)s now has the role: %(role)s.") % {
        "who": membership.user.username,
        "role": _NAMES[membership.role],
    }


def members_of(project, by) -> list:
    """Who is in the project now, as *by* sees them in the settings.

    Each with the role to show (``shown_role``), its name, and whether *by* may
    change it (``may_change``).
    """
    rows = (
        project.memberships.filter(active_membership_q())
        .select_related("user", "project")
        .order_by("joined_at", "pk")
    )
    members = list(rows)
    for membership in members:
        membership.shown_role = role_of(membership)
        membership.role_name = (
            membership.get_role_display()
            if membership.user_id == project.owner_id
            else _NAMES[membership.shown_role]
        )
        membership.may_change = may_touch(membership, by)
        membership.is_me = membership.user_id == by.pk
        membership.roles = GUEST_ROLES if is_guest_member(membership) else MEMBER_ROLES
    return members


# EOF
