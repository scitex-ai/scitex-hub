"""Refuse to (re)create a user's ``data/users/<name>`` home for a gone user.

Terminal, SSH-gateway and project-clone provisioning all create the home
folder. They can run after the account deletion removed it (a task queued
before the deletion, a websocket that was still open), which resurrected
``data/users/<name>/proj/dotfiles`` seconds after the files step.

Call :func:`assert_home_provisionable` immediately before the mkdir, not at
enqueue time: a task queued before the deletion must still be refused.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model


class HomeProvisioningRefused(RuntimeError):
    """The user is gone, inactive or being deleted; no home is created."""


def home_refusal_reason(username: str) -> str | None:
    """Return why ``username``'s home must not be created, or None if it may."""
    from apps.infra.accounts_app.models import AccountDeletion

    if not username:
        return "empty username"
    user = get_user_model().objects.filter(username=username).first()
    if user is None:
        return "user does not exist"
    if not user.is_active:
        return "user is inactive"
    # Matched by user id, not name: a later account that reuses the name of a
    # deleted one is a different user and gets its home as usual.
    if AccountDeletion.objects.filter(user_id=user.pk).exists():
        # pending / failed / completed: this account is being, or was, removed.
        return "account deletion in progress or completed"
    return None


def assert_home_provisionable(username: str) -> None:
    reason = home_refusal_reason(username)
    if reason:
        raise HomeProvisioningRefused(
            f"Refusing to create home for {username!r}: {reason}"
        )
