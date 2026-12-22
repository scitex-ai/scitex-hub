"""Periodic tasks of the assistant."""

from __future__ import annotations

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="apps.infra.llm_app.tasks.purge_old_turn_records")
def purge_old_turn_records() -> int:
    """Delete the turn records whose period is over; safe to run again."""
    from .turn_retention import purge_expired

    try:
        return purge_expired()
    except Exception as exc:
        # The type only: a database error may quote what the record holds.
        logger.error(
            "expired assistant turn records were NOT deleted: %s", type(exc).__name__
        )
        raise


# EOF
