"""How long assistant turn records stay, and what people are told about it.

Operator, 2026-12-22 (mail uid 3556, option 1a): a record is kept for one year
from its own turn's start, then deleted automatically; it outlives the account
until then. The period is ``SCITEX_HUB_ASSISTANT_TURN_RECORD_RETENTION_DAYS``
(365). Every sentence shown to users takes the period from here, so it stays
true when the setting changes.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)


def _days() -> int:
    return settings.SCITEX_HUB_ASSISTANT_TURN_RECORD_RETENTION_DAYS


def _period() -> str:
    days = _days()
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
    if not kept_count(user.pk):
        return ""
    return _(
        "Not deleted: the records of what you sent to, and received from, an AI "
        "that records its use. Each is kept for %(period)s from that use and "
        "then deleted automatically."
    ) % {"period": _period()}


def cutoff(now: datetime | None = None) -> datetime:
    """A turn started at this moment or before is past its period."""
    return (now or timezone.now()) - timedelta(days=_days())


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
    from .models import AssistantTurnRecord
    from .turn_copies import erase_copies

    limit = cutoff(now)
    with transaction.atomic():
        expired = AssistantTurnRecord.objects.filter(started_at__lte=limit)
        erase_copies(expired, limit)
        count, _models = expired.delete()
    logger.info("deleted %d assistant turn records started by %s", count, limit)
    return count


# EOF
