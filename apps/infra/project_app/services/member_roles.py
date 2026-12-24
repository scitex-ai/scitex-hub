"""The role of somebody who is in a project already: what it allows, and changing it.

Which level a role gives is ``ProjectMembership.LEVEL_OF_ROLE`` and nowhere
else. Only the owner of a project may change a role, as only the owner opens its
settings. The owner has no role to change, and a guest never gets to manage.
"""

from __future__ import annotations

from django.db import transaction
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, pgettext_lazy

from apps.infra.project_app.models import GuestInvite, ProjectMembership
from apps.infra.project_app.models.repository.project import active_membership_q

from . import guest_access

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
        gettext_lazy("the same as Edit. Members and settings stay with the owner."),
    ),
)
#: The gate keeps guests from the apps and the AI.
_GUEST_EDITS = gettext_lazy("also changes files, without apps and AI.")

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


def _checked(membership, role: str) -> None:
    if role not in _NAMES:
        raise RoleRefused(400, _("This role does not exist."))
    if membership.user_id == membership.project.owner_id:
        raise RoleRefused(403, _("The owner's role cannot be changed."))
    if role == "admin" and is_guest_member(membership):
        raise RoleRefused(403, _("A guest cannot manage a project."))


def change_role(project, member_id: str, role: str, by, *, request=None):
    """Give a member another role; returns the membership, or ``RoleRefused``.

    Saved through the model, so whoever listens to memberships (running
    notebooks end when somebody may no longer edit) hears of it. The end date
    of a guest stays as it is.
    """
    if by.pk != project.owner_id:
        raise RoleRefused(403, _("Only the owner of the project may change roles."))
    with transaction.atomic():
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
        _checked(membership, role)
        membership.role = role
        membership.permission_level = ProjectMembership.LEVEL_OF_ROLE[role]
        membership.save(update_fields=["role", "permission_level"])
        invite = _show_on_invite(membership)
    if is_guest_member(membership):
        guest_access.audit(
            "role_changed",
            user=by,
            project=project,
            invite=invite,
            request=request,
            guest_id=membership.user_id,
            role=role,
        )
    return membership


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


def members_of(project) -> list:
    """Who is in the project now, each with the role to show (``shown_role``)."""
    rows = (
        project.memberships.filter(active_membership_q())
        .select_related("user", "project")
        .order_by("joined_at", "pk")
    )
    members = list(rows)
    for membership in members:
        membership.shown_role = role_of(membership)
        membership.is_owner = membership.user_id == project.owner_id
        membership.roles = GUEST_ROLES if is_guest_member(membership) else MEMBER_ROLES
    return members


# EOF
