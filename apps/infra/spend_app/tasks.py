"""Celery beat entry points (scheduled in config/settings/settings_celery.py)."""

from __future__ import annotations

import logging

from celery import shared_task

logger = logging.getLogger("scitex")


def _sweep(active_only: bool) -> dict:
    """Recompute, alert and enforce every account in scope, then dunning.

    One account's failure, or an account whose username cannot name its
    workspace (``invalid_username``), is skipped and counted, never fatal.
    """
    from .services import dunning, enforcement
    from .services.per_user import run_per_user

    spend = run_per_user(
        enforcement.users_to_sweep(active_only=active_only).distinct(),
        enforcement.sweep_user,
        loop="spend_sweep",
        require_workspace_name=True,  # the snapshot scans data/users/<username>
    )
    from .credits import give_back

    given_back = give_back.settle_all()
    past_due = dunning.sweep_all()
    result = {
        "swept": spend.done,
        "failed": spend.failed,
        "invalid_username": spend.invalid_username,
        "skipped": dict(spend.skipped),
        "given_back": given_back,
        "past_due": past_due.done,
        "past_due_skipped": dict(past_due.skipped),
    }
    if spend.failed or past_due.skipped:
        logger.error("spend sweep: %s", result)
    elif spend.skipped:
        logger.warning("spend sweep: %s", result)
    return result


@shared_task(name="apps.infra.spend_app.tasks.sweep_active_spend")
def sweep_active_spend():
    """Every 5 min: accounts with work in flight or a payment problem."""
    return _sweep(active_only=True)


@shared_task(name="apps.infra.spend_app.tasks.sweep_all_spend")
def sweep_all_spend():
    """Hourly: every recently active account (storage-only usage included)."""
    return _sweep(active_only=False)
