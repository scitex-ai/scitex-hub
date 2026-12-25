"""Guest access periodic task."""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    name="apps.infra.project_app.tasks.expire_guest_access",
    soft_time_limit=120,
    time_limit=180,
)
def expire_guest_access():
    """Remove expired time-boxed (guest) project memberships.

    Access checks already ignore an expired membership and every signed-in
    request expires its own account's; this sweep keeps owners' member lists
    and every other reader exact.
    """
    from apps.infra.project_app.services.guest_access import expire_due_access

    removed = expire_due_access()
    if removed:
        logger.info("Expired %d guest memberships", removed)
    return removed
