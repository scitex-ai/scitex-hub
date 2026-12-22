"""How long assistant turn records stay, and what people are told about it.

Operator, 2026-12-22 (mail uid 3556, option 1a): a record is kept for one year
from its own turn's start, then deleted automatically; it outlives the account
until then. The period is ``SCITEX_HUB_ASSISTANT_TURN_RECORD_RETENTION_DAYS``
(365). Every sentence shown to users takes the period from here, so it stays
true when the setting changes. The setting may shorten the period, never
lengthen it (``settings_chat``).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)


def kept_days() -> int:
    return settings.SCITEX_HUB_ASSISTANT_TURN_RECORD_RETENTION_DAYS


def _period() -> str:
    days = kept_days()
    return _("one year") if days == 365 else _("%(days)d days") % {"days": days}


def record_notice() -> str:
    """What the pane says, before anything is sent, on a recording destination."""
    return _(
        "What you send to this AI and what it returns are recorded, and SciTeX "
        "staff can read them. The records are kept for %(period)s from each use, "
        "even if you delete your account, and are then deleted together with "
        "those messages in your conversation. Files saved in your project are "
        "yours and are not part of this."
    ) % {"period": _period()}


def kept_after_deletion(user) -> str:
    """What *user* is told when deleting the account; "" without any record."""
    from .assistant.approval import only_approved_id

    said = []
    if kept_count(user.pk):
        said.append(
            _(
                "Not deleted: the records of what you sent to, and received from, an AI "
                "that records its use. Each is kept for %(period)s from that use and "
                "then deleted automatically."
            )
        )
    if only_approved_id(user.pk):
        said.append(
            _(
                "Your account may only use approved AI. A code made from your e-mail "
                "address, not the address itself, is kept for %(period)s, so that "
                "this also applies if you sign up again."
            )
        )
    return " ".join(said) % {"period": _period()} if said else ""


def cutoff(now: datetime | None = None) -> datetime:
    """A turn started at this moment or before is past its period."""
    return (now or timezone.now()) - timedelta(days=kept_days())


def unexpired(records):
    """Only the records still within their period, purged or not."""
    return records.filter(started_at__gt=cutoff())


def kept_count(user_id: int) -> int:
    """How many records outlive the account (for its deletion audit record)."""
    from .models import AssistantTurnRecord

    return unexpired(AssistantTurnRecord.objects.filter(user_id=user_id)).count()


def purge_expired(now: datetime | None = None) -> int:
    """Delete the records whose period is over, with the Hub's other copies of
    the same turns (``turn_copies``), all or nothing; the number deleted."""
    from .models import AssistantLimitedEmail, AssistantTurnRecord
    from .turn_copies import erase_copies

    limit = cutoff(now)
    with transaction.atomic():
        expired = AssistantTurnRecord.objects.filter(started_at__lte=limit)
        erase_copies(expired, limit)
        count = expired.count()
        expired.delete()
        AssistantLimitedEmail.objects.filter(created_at__lte=limit).delete()
    logger.info("deleted %d assistant turn records started by %s", count, limit)
    return count


# EOF
