"""Atomic writes to a ProjectService row (review N1).

``config`` holds keys with different writers: the status refresh
(``healthy``, ``checked_at``), the hand-off (``handoff_nonce``), logout
(``cookie_gen``), stop (``stop_reason``). Saving a whole, possibly stale
copy of ``config`` silently undoes another writer's change: a consumed
hand-off nonce comes back, or a logout revocation is lost. So every write
goes through :func:`update_service`: lock the row, merge only the named
keys into its *current* config, and write only the named fields.
"""

from __future__ import annotations

from typing import Iterable

from django.db import transaction


def update_service(
    service,
    *,
    config: dict | None = None,
    bump: Iterable[str] = (),
    status_in: Iterable[str] | None = None,
    **fields,
) -> bool:
    """Atomically update one row; return whether it was written.

    ``config``: keys merged into the row's current config. ``bump``: integer
    config counters incremented under the lock. ``fields``: model fields set
    as given. ``status_in``: write nothing unless the row's *current* status
    is one of these (a stale caller must not resurrect a stopped row).

    The in-memory ``service`` is refreshed from the locked row either way, so
    callers see the true status and config afterwards.
    """
    from apps.workspace.console_app.models import ProjectService

    bump = tuple(bump)
    with transaction.atomic():
        row = ProjectService.objects.select_for_update().filter(pk=service.pk).first()
        if row is None:
            return False
        wrote = status_in is None or row.status in tuple(status_in)
        if wrote:
            changed = list(fields)
            for name, value in fields.items():
                setattr(row, name, value)
            if config or bump:
                merged = {**(row.config or {}), **(config or {})}
                for key in bump:
                    merged[key] = int(merged.get(key, 0)) + 1
                row.config = merged
                changed.append("config")
            if changed:
                row.save(update_fields=changed)
    service.status = row.status
    service.config = row.config
    service.stopped_at = row.stopped_at
    return wrote
