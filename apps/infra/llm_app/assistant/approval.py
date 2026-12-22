"""Who may use which AI: approvals per person, and accounts limited to them.

* A destination whose entry says ``"requires_approval": true`` is closed to
  everybody, staff and superusers included, without a valid
  ``AssistantDestinationApproval``.
* An account with ``AssistantAccountRule.only_approved_destinations`` (a trial
  account) may use nothing else: every destination it has no valid approval for
  is closed to it, whatever the entry says, so a model added later is closed
  too. So are the ways past the destination list: the person's own provider key
  and the SciTeX-funded messages. With no valid approval it has no AI at all.

Both are read on every request, so a change takes effect on the next one with
no restart, and both fail closed: when the database cannot be read, the account
counts as limited and as not approved.
"""

from __future__ import annotations

import logging

from django.db import DatabaseError
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)


def is_approved(user, destination_id: str) -> bool:
    """Whether *user* holds a valid approval for *destination_id* right now."""
    try:
        return valid_approval(user, destination_id) is not None
    except DatabaseError as exc:
        logger.error("AI approval not readable, refused: %s", type(exc).__name__)
        return False


def valid_approval(user, destination_id: str):
    """*user*'s valid approval for *destination_id*, or ``None``."""
    from apps.infra.llm_app.models import AssistantDestinationApproval as Approval

    if not getattr(user, "is_authenticated", False):
        return None
    return Approval.objects.filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
        user_id=user.pk,
        destination_id=destination_id,
        status=Approval.Status.APPROVED,
        **dict.fromkeys(Approval.CONFIRMATIONS, True),
    ).first()


def only_approved(user) -> bool:
    """Whether this account may use approved destinations only."""
    if not getattr(user, "is_authenticated", False):
        return False
    return only_approved_id(user.pk)


def only_approved_id(user_id: int) -> bool:
    """:func:`only_approved` by the account's id."""
    from apps.infra.llm_app.models import AssistantAccountRule

    try:
        return AssistantAccountRule.objects.filter(
            user_id=user_id, only_approved_destinations=True
        ).exists()
    except DatabaseError as exc:
        logger.error("AI account rule not readable, refused: %s", type(exc).__name__)
        return True


def not_approved_message() -> str:
    """Why this destination refused the person."""
    return _(
        "This AI can only be used by people an administrator has approved, "
        "and your account has no valid approval. Contact the administrator."
    )


def no_ai_message() -> str:
    """Why a limited account has no AI at all, or not this way of using one."""
    return _(
        "Your account can only use AI that an administrator has approved for "
        "it, and it has no valid approval for this. Contact the administrator."
    )


# EOF
