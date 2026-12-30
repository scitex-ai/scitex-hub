"""Step outcomes, exceptions and the per-step audit writer."""

from __future__ import annotations

import logging
from typing import Callable

from django.utils import timezone

from apps.infra.accounts_app.models import AccountDeletion

logger = logging.getLogger(__name__)


OK, FAILED, ABSENT = "ok", "failed", "absent"


class AccountDeletionRefused(RuntimeError):
    """Deletion would destroy data that is not the user's alone; nothing was done."""


class AccountDeletionIncomplete(RuntimeError):
    """Some artifacts could not be removed; ``record`` says which."""

    def __init__(self, record: AccountDeletion):
        self.record = record
        super().__init__(
            f"Account deletion #{record.pk} of {record.username!r} incomplete: "
            f"{', '.join(record.failed_steps())} failed"
        )


def _record_step(record: AccountDeletion, name: str, status: str, detail: str) -> None:
    record.steps[name] = {
        "status": status,
        "detail": detail[:500],
        "at": timezone.now().isoformat(),
    }
    record.save(update_fields=["steps", "updated_at"])


def _run(record: AccountDeletion, name: str, func: Callable) -> bool:
    """Run one step; record the outcome; never let an exception escape."""
    if record.steps.get(name, {}).get("status") in (OK, ABSENT):
        return True  # done on an earlier attempt
    try:
        status, detail = func()
    except Exception as exc:  # noqa: BLE001 - recorded, then raised by caller
        # Type and message only: driver/HTTP messages here carry no secrets
        # (Gitea errors are sanitised by the client, store errors by
        # deprovision_tenant) and an operator needs them to retry.
        _record_step(record, name, FAILED, f"{type(exc).__name__}: {exc}")
        logger.error(
            "Account deletion #%s (%s): step %s failed: %s",
            record.pk,
            record.username,
            name,
            type(exc).__name__,
        )
        return False
    _record_step(record, name, status, detail)
    return True
