"""Who may use a destination whose entry says ``"requires_approval": true``.

Closed by default: without a valid ``AssistantDestinationApproval`` nobody,
staff and superusers included, sees the destination or can send to it. The row
is read on every request, so granting, revoking and expiry take effect on the
next one with no restart.
"""

from __future__ import annotations

from django.db.models import Q
from django.utils import timezone


def is_approved(user, destination_id: str) -> bool:
    """Whether *user* holds a valid approval for *destination_id* right now."""
    return valid_approval(user, destination_id) is not None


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


# EOF
