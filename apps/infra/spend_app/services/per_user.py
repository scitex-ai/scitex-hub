"""Run one step for each account; one account's failure never stops the rest.

Every scheduled per-account loop (the spend sweep, dunning, storage scans)
goes through :func:`run_per_user`. An account whose step raises, or whose
username cannot name its workspace directory, is skipped with ONE structured
warning carrying its id and a reason, and counted; the loop goes on.

The warning never carries the username, the email, or the exception message
(which may contain either): only the account id, the reason, and the loop.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Iterable

from .storage_scan import username_names_a_workspace

logger = logging.getLogger("scitex")

INVALID_USERNAME = "invalid_username"


@dataclass
class Tally:
    """How a per-account loop went: accounts done, and skips by reason."""

    done: int = 0
    skipped: Counter = field(default_factory=Counter)

    @property
    def failed(self) -> int:
        """Skips caused by an error (not by an invalid username)."""
        return sum(
            n for reason, n in self.skipped.items() if reason != INVALID_USERNAME
        )

    @property
    def invalid_username(self) -> int:
        return self.skipped[INVALID_USERNAME]


def skip(tally: Tally, *, loop: str, user_id, reason: str) -> None:
    tally.skipped[reason] += 1
    logger.warning("per_user_skip loop=%s user_id=%s reason=%s", loop, user_id, reason)


def run_per_user(
    users: Iterable,
    step: Callable,
    *,
    loop: str,
    require_workspace_name: bool = False,
) -> Tally:
    """Call ``step(user)`` for each user, isolating failures per user.

    ``require_workspace_name``: skip (reason ``invalid_username``) an account
    whose username does not name exactly one directory under ``data/users``,
    for steps that measure or touch that directory.
    """
    tally = Tally()
    for user in users:
        if require_workspace_name and not username_names_a_workspace(user.username):
            skip(tally, loop=loop, user_id=user.pk, reason=INVALID_USERNAME)
            continue
        try:
            step(user)
        except Exception as exc:
            skip(tally, loop=loop, user_id=user.pk, reason=type(exc).__name__)
            # The traceback can quote personal data; keep it out of the warning.
            logger.debug(
                "per_user_skip loop=%s user_id=%s", loop, user.pk, exc_info=True
            )
            continue
        tally.done += 1
    return tally


__all__ = ["INVALID_USERNAME", "Tally", "run_per_user", "skip"]
