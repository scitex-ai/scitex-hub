"""Guest access lifecycle: identity, audit, invites, acceptance, revocation, expiry."""

from __future__ import annotations

import logging
import re
from datetime import timedelta

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy, override

from apps.infra.project_app.models.projects.guest import (
    DEFAULT_ACCESS_DAYS,
    MAX_ACCESS_DAYS,
    MIN_ACCESS_DAYS,
    GuestAccessEvent,
    GuestInvite,
    hash_invite_token,
)

logger = logging.getLogger(__name__)

#: Token lookups (open, accept) allowed per client address per window.
TOKEN_LOOKUPS_PER_WINDOW = 30
TOKEN_LOOKUP_WINDOW_SECONDS = 600
#: Unaccepted, unexpired invites one project may have at a time.
MAX_PENDING_INVITES_PER_PROJECT = 20
_RL_PREFIX = "guest_invite:lookup:"


class GuestAccessError(Exception):
    """A refused guest-access operation; ``message`` is safe to show."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


# ---------------------------------------------------------------------------
# identity
# ---------------------------------------------------------------------------


def is_guest(user) -> bool:
    """Whether ``user`` is a signed-in guest account."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return False
    from apps.infra.accounts_app.models import UserProfile

    # The guest flag lives on the profile, so an account without one (or a
    # non-model user object) is never a guest.
    try:
        profile = user.profile
    except (UserProfile.DoesNotExist, AttributeError):
        return False
    return getattr(profile, "account_type", None) == UserProfile.ACCOUNT_GUEST


# ---------------------------------------------------------------------------
# audit
# ---------------------------------------------------------------------------


_INVITE_PATH = re.compile(r"^(/invitations/guest/)(?!upgrade/)([^/]+)(/.*)?$")


def redact_path(path: str) -> str:
    """``path`` with any invite token replaced: the audit log must not become
    a second place a live token can be read from (the DB keeps only digests)."""
    return _INVITE_PATH.sub(
        lambda m: f"{m.group(1)}<token>{m.group(3) or ''}", path or ""
    )


def audit(
    action,
    *,
    user=None,
    project=None,
    invite=None,
    request=None,
    status_code=None,
    **detail,
):
    """Append one ``GuestAccessEvent``. Never raises into the caller."""
    try:
        GuestAccessEvent.objects.create(
            user=user if getattr(user, "pk", None) else None,
            project=project,
            invite=invite,
            action=action,
            method=(request.method if request is not None else "")[:10],
            path=redact_path(request.path if request is not None else "")[:500],
            status_code=status_code,
            detail=detail,
        )
    except Exception:  # audit must not break the request it records
        logger.exception("guest audit write failed (%s)", action)


# ---------------------------------------------------------------------------
# invites
# ---------------------------------------------------------------------------


def token_lookup_allowed(request) -> bool:
    """Per-address rate limit on invite-token lookups (replay / guessing)."""
    from apps.client_ip import get_client_ip

    key = _RL_PREFIX + (get_client_ip(request) or "unknown")
    if cache.add(key, 1, TOKEN_LOOKUP_WINDOW_SECONDS):
        return True
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, TOKEN_LOOKUP_WINDOW_SECONDS)
        return True
    return count <= TOKEN_LOOKUPS_PER_WINDOW


def find_invite(raw_token: str):
    """The invite for ``raw_token``, or ``None``. Looked up by digest only."""
    if not raw_token or len(raw_token) > 128:
        return None
    return (
        GuestInvite.objects.select_related("project", "project__owner", "invited_by")
        .filter(token_hash=hash_invite_token(raw_token))
        .first()
    )


def _clean_days(access_days) -> int:
    try:
        days = int(DEFAULT_ACCESS_DAYS if access_days in (None, "") else access_days)
    except (TypeError, ValueError):
        raise GuestAccessError(
            gettext_lazy("Access length must be a number of days.")
        ) from None
    if not MIN_ACCESS_DAYS <= days <= MAX_ACCESS_DAYS:
        raise GuestAccessError(
            gettext_lazy("Access length must be %(low)s-%(high)s days.")
            % {"low": MIN_ACCESS_DAYS, "high": MAX_ACCESS_DAYS}
        )
    return days


def create_invite(
    project,
    invited_by,
    *,
    email="",
    role=GuestInvite.ROLE_VIEWER,
    access_days=DEFAULT_ACCESS_DAYS,
    request=None,
):
    """Create an invite; returns ``(invite, raw_token)``.

    For who manages the project (``Project.can_manage``).
    """
    if not project.can_manage(invited_by):
        raise GuestAccessError(
            gettext_lazy("Only who manages the project may do this.")
        )
    if role not in GuestInvite.MEMBER_ROLE:
        raise GuestAccessError(gettext_lazy("Choose viewer, commenter or editor."))
    days = _clean_days(access_days)
    email = (email or "").strip().lower()
    if email:
        try:
            validate_email(email)
        except ValidationError:
            raise GuestAccessError(
                gettext_lazy("Enter a valid email address.")
            ) from None
        if email in {(u.email or "").lower() for u in (invited_by, project.owner)}:
            raise GuestAccessError(
                gettext_lazy("You already own this project.")
                if invited_by == project.owner
                else gettext_lazy("This person is in the project already.")
            )
        if GuestInvite.objects.filter(
            project=project,
            email=email,
            status=GuestInvite.STATUS_PENDING,
            link_expires_at__gt=timezone.now(),
        ).exists():
            raise GuestAccessError(
                gettext_lazy("An invite to this address is already pending.")
            )

    # Pending invites are capped per project, so the invite form cannot be
    # turned into a mail cannon aimed at arbitrary addresses.
    pending = GuestInvite.objects.filter(
        project=project,
        status=GuestInvite.STATUS_PENDING,
        link_expires_at__gt=timezone.now(),
    ).count()
    if pending >= MAX_PENDING_INVITES_PER_PROJECT:
        raise GuestAccessError(
            gettext_lazy(
                "Too many pending invites. Revoke some or wait for them to expire."
            )
        )

    from apps.infra.spend_app.services import gate

    try:
        gate.check_collaborator_quota(project, pending_invites=True)
    except gate.Refused as exc:
        raise GuestAccessError(exc.message) from None

    raw = GuestInvite.new_token()
    invite = GuestInvite.objects.create(
        project=project,
        invited_by=invited_by,
        email=email,
        role=role,
        access_days=days,
        token_hash=hash_invite_token(raw),
        # The owner's chosen days, as shown next to the invite ("link valid
        # until"). A fixed 7-day link under a 30-day choice read as a bug
        # (beta review 2026-12-15); the owner can cancel the link at any time.
        link_expires_at=timezone.now() + timedelta(days=days),
    )
    audit(
        "invite_created",
        user=invited_by,
        project=project,
        invite=invite,
        request=request,
        role=role,
        access_days=days,
        by_email=bool(email),
    )
    return invite, raw


def accept_invite(invite, user, *, request=None):
    """Redeem ``invite`` for ``user``; returns the new membership.

    Single use, under a row lock: a replayed or concurrent second redemption
    finds the invite no longer pending.
    """

    if user is None or not user.is_authenticated or not user.is_active:
        raise GuestAccessError(gettext_lazy("Sign in to accept this invite."))
    try:
        membership = _redeem(invite, user)
        invite.refresh_from_db()
    except GuestAccessError as exc:
        # Outside the transaction, so the refusal is recorded even though the
        # redemption rolled back. The record is in English, whoever asked.
        with override("en"):
            reason = str(exc.message)
        audit(
            "accept_refused",
            user=user,
            project=invite.project,
            invite=invite,
            request=request,
            reason=reason,
        )
        raise
    audit(
        "invite_accepted",
        user=user,
        project=invite.project,
        invite=invite,
        request=request,
        role=invite.role,
    )
    return membership


def _redeem(invite, user):
    """The locked, single-use redemption itself (see :func:`accept_invite`)."""
    from apps.infra.project_app.models import ProjectMembership

    with transaction.atomic():
        invite = GuestInvite.objects.select_for_update().get(pk=invite.pk)
        project = invite.project
        if not invite.is_redeemable():
            raise GuestAccessError(gettext_lazy("This invite is no longer valid."))
        if project.owner_id == user.pk:
            raise GuestAccessError(gettext_lazy("You already own this project."))
        if invite.email and invite.email != (user.email or "").strip().lower():
            raise GuestAccessError(
                gettext_lazy("This invite was sent to a different email address.")
            )
        existing = ProjectMembership.objects.filter(project=project, user=user).first()
        now = timezone.now()
        if existing and (existing.expires_at is None or existing.expires_at > now):
            raise GuestAccessError(
                gettext_lazy("You already have access to this project.")
            )
        if existing:
            existing.delete()  # an expired grant is replaced, never extended

        from apps.infra.spend_app.services import gate

        try:
            gate.check_collaborator_quota(project)
        except gate.Refused as exc:
            raise GuestAccessError(exc.message) from None

        expires_at = now + timedelta(days=invite.access_days)
        membership = ProjectMembership.objects.create(
            project=project,
            user=user,
            role=invite.membership_role,
            permission_level=invite.permission_level,
            invited_by=invite.invited_by,
            expires_at=expires_at,
        )
        invite.status = GuestInvite.STATUS_ACCEPTED
        invite.accepted_by = user
        invite.accepted_at = now
        invite.access_expires_at = expires_at
        invite.save(
            update_fields=[
                "status",
                "accepted_by",
                "accepted_at",
                "access_expires_at",
            ]
        )
    return membership


def _remove_membership_of(invite):
    from apps.infra.project_app.models import ProjectMembership

    if invite.accepted_by_id is None:
        return 0
    deleted, _ = ProjectMembership.objects.filter(
        project=invite.project,
        user_id=invite.accepted_by_id,
        expires_at__isnull=False,  # never touches a permanent collaborator
    ).delete()
    return deleted


def revoke_invite(invite, by, *, request=None):
    """Revoke a pending or active invite. Takes effect at once.

    For who manages the project (``Project.can_manage``).
    """
    if not invite.project.can_manage(by):
        raise GuestAccessError(
            gettext_lazy("Only who manages the project may do this.")
        )
    with transaction.atomic():
        invite = GuestInvite.objects.select_for_update().get(pk=invite.pk)
        if invite.status in (GuestInvite.STATUS_REVOKED,):
            return invite
        _remove_membership_of(invite)
        invite.status = GuestInvite.STATUS_REVOKED
        invite.revoked_at = timezone.now()
        invite.revoked_by = by
        invite.save(update_fields=["status", "revoked_at", "revoked_by"])
    audit(
        "access_revoked",
        user=by,
        project=invite.project,
        invite=invite,
        request=request,
        guest_id=invite.accepted_by_id,
    )
    return invite


def expire_due_access(user=None) -> int:
    """Delete expired time-boxed memberships (for ``user``, or everyone).

    Returns how many memberships were removed. Called on every signed-in
    request (for that account) and by the periodic ``expire_guest_access``
    task (for everyone).
    """
    from apps.infra.project_app.models import ProjectMembership

    now = timezone.now()
    due = ProjectMembership.objects.filter(expires_at__lte=now)
    if user is not None:
        due = due.filter(user=user)
    removed = 0
    for membership in due.select_related("project", "user"):
        invites = GuestInvite.objects.filter(
            project=membership.project,
            accepted_by=membership.user,
            status=GuestInvite.STATUS_ACCEPTED,
        )
        for invite in invites:
            invite.status = GuestInvite.STATUS_EXPIRED
            invite.save(update_fields=["status"])
            audit(
                "access_expired",
                user=membership.user,
                project=membership.project,
                invite=invite,
            )
        membership.delete()
        removed += 1
    return removed
