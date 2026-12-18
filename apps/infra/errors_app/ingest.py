"""Write a batch of scrubbed events into the store, storm-safe.

Storm protection, in order of where it bites:

* **Coalescing.** A batch is grouped by fingerprint first, so N identical
  events cost one ``UPDATE count = count + N`` -- not N rows.
* **Sampling.** At most one ``ErrorEvent`` per group per
  ``ERRORS_SAMPLE_INTERVAL_SECONDS`` (60), and only the newest
  ``ERRORS_SAMPLES_PER_GROUP`` (50) are kept.
* **New-group cap.** At most ``ERRORS_NEW_GROUPS_PER_HOUR`` (200) new
  fingerprints per hour across all processes (cache counter). Beyond it,
  events are counted into one synthetic "new-fingerprint cap reached" group,
  so a bug that embeds a fresh random string in every message cannot fill the
  table.
* **Affected users** are capped at ``ERRORS_USERS_PER_GROUP`` (10 000) rows.
* Events the handler's queue had to drop arrive as ``dropped`` and are counted
  into a synthetic "events dropped" group.

Notifications (new fingerprint, regression) are sent after the rows commit.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from .models import ErrorEvent, ErrorGroup, ErrorGroupUser

STORM_NEW_CAP = "storm:new-fingerprint-cap"
STORM_DROPPED = "storm:queue-full"


def _setting(name: str, default: int) -> int:
    return int(getattr(settings, name, default))


def _synthetic_fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


@dataclass
class _Agg:
    fingerprint: str
    first: dict
    last: dict
    count: int = 0
    users: set = field(default_factory=set)


def _synthetic_event(key: str, title: str, when) -> dict:
    return {
        "fingerprint": _synthetic_fingerprint(key),
        "timestamp": when,
        "level": "ERROR",
        "logger": "apps.infra.errors_app",
        "source": "errors_app",
        "exc_type": "",
        "title": title,
        "culprit": "",
        "message": title,
        "stacktrace": "",
        "request_method": "",
        "request_path": "",
        "user_id": None,
        "app": "",
        "release": "",
        "hostname": "",
        "process_role": "",
    }


def _aggregate(events: list[dict]) -> dict[str, _Agg]:
    aggs: dict[str, _Agg] = {}
    for event in events:
        fp = event["fingerprint"]
        agg = aggs.get(fp)
        if agg is None:
            agg = aggs[fp] = _Agg(fp, event, event)
        agg.count += 1
        if event["timestamp"] >= agg.last["timestamp"]:
            agg.last = event
        if event["timestamp"] < agg.first["timestamp"]:
            agg.first = event
        if event.get("user_id") is not None:
            agg.users.add(event["user_id"])
    return aggs


def _new_group_allowed() -> bool:
    """Atomic per-hour counter shared by every process (Redis in deployments)."""
    cap = _setting("ERRORS_NEW_GROUPS_PER_HOUR", 200)
    key = f"errors-app:new-groups:{int(time.time() // 3_600)}"
    try:
        cache.add(key, 0, timeout=7_200)
        return cache.incr(key) <= cap
    except Exception:
        return True  # no shared counter: still bounded by the queue and sampling


def _apply_new_group_cap(aggs: dict[str, _Agg], now) -> dict[str, _Agg]:
    existing = set(
        ErrorGroup.objects.filter(fingerprint__in=list(aggs)).values_list(
            "fingerprint", flat=True
        )
    )
    capped = 0
    for fp in [fp for fp in aggs if fp not in existing]:
        if fp.startswith("storm:") or _new_group_allowed():
            continue
        capped += aggs.pop(fp).count
    if capped:
        _merge_synthetic(
            aggs,
            STORM_NEW_CAP,
            "Error storm: new-fingerprint cap reached (events counted, not grouped)",
            capped,
            now,
        )
    return aggs


def _merge_synthetic(aggs, key, title, count, now) -> None:
    event = _synthetic_event(key, title, now)
    fp = event["fingerprint"]
    agg = aggs.get(fp) or _Agg(fp, event, event)
    agg.count += count
    aggs[fp] = agg


def record_events(events: list[dict], dropped: int = 0) -> list[tuple[str, int]]:
    """Persist a batch; return ``[(kind, group_id)]`` notifications sent."""
    now = timezone.now()
    aggs = _apply_new_group_cap(_aggregate(events), now) if events else {}
    if dropped:
        _merge_synthetic(
            aggs,
            STORM_DROPPED,
            "Error storm: events dropped (capture queue full)",
            dropped,
            now,
        )
    notices: list[tuple[str, ErrorGroup, dict]] = []
    for agg in aggs.values():
        kind, group = _record_group(agg, now)
        if kind:
            notices.append((kind, group, agg.last))

    from .notify import notify

    return [(kind, group.pk) for kind, group, ev in notices if notify(kind, group, ev)]


def _record_group(agg: _Agg, now) -> tuple[str | None, ErrorGroup]:
    first, last = agg.first, agg.last
    with transaction.atomic():
        # get_or_create creates inside its own savepoint and, on a lost race
        # (IntegrityError on the unique fingerprint), re-reads the winner's row.
        group, created = ErrorGroup.objects.get_or_create(
            fingerprint=agg.fingerprint,
            defaults=dict(
                title=first["title"] or "(no message)",
                exc_type=first["exc_type"],
                logger_name=first["logger"],
                level=first["level"],
                source=first["source"],
                culprit=first["culprit"],
                count=agg.count,
                first_seen=first["timestamp"],
                last_seen=last["timestamp"],
                first_release=first["release"],
                last_release=last["release"],
            ),
        )

        kind = "new" if created else None
        if not created:
            ErrorGroup.objects.filter(pk=group.pk).update(
                count=F("count") + agg.count,
                last_seen=last["timestamp"],
                last_release=last["release"] or F("last_release"),
            )
            # Conditional update: exactly one process wins the regression.
            if ErrorGroup.objects.filter(
                pk=group.pk, status=ErrorGroup.Status.RESOLVED
            ).update(status=ErrorGroup.Status.OPEN, regressed_at=now):
                kind = "regression"

        _record_users(group, agg.users)
        _record_sample(group, last, now)
    group.refresh_from_db()
    return kind, group


def _record_users(group: ErrorGroup, users: set) -> None:
    if not users:
        return
    cap = _setting("ERRORS_USERS_PER_GROUP", 10_000)
    if group.user_count >= cap:
        return
    ErrorGroupUser.objects.bulk_create(
        [ErrorGroupUser(group=group, user_id=uid) for uid in users],
        ignore_conflicts=True,
    )
    ErrorGroup.objects.filter(pk=group.pk).update(
        user_count=ErrorGroupUser.objects.filter(group=group).count()
    )


def _record_sample(group: ErrorGroup, event: dict, now) -> None:
    interval = timedelta(seconds=_setting("ERRORS_SAMPLE_INTERVAL_SECONDS", 60))
    won = ErrorGroup.objects.filter(
        Q(last_sample_at__isnull=True) | Q(last_sample_at__lte=now - interval),
        pk=group.pk,
    ).update(last_sample_at=now)
    if not won:
        return
    ErrorEvent.objects.create(
        group=group,
        timestamp=event["timestamp"],
        level=event["level"],
        message=event["message"],
        stacktrace=event["stacktrace"],
        request_method=event["request_method"],
        request_path=event["request_path"],
        user_id=event["user_id"],
        app=event["app"],
        release=event["release"],
        hostname=event["hostname"],
        process_role=event["process_role"],
    )
    keep = _setting("ERRORS_SAMPLES_PER_GROUP", 50)
    stale = list(
        ErrorEvent.objects.filter(group=group)
        .order_by("-timestamp", "-pk")
        .values_list("pk", flat=True)[keep:]
    )
    if stale:
        ErrorEvent.objects.filter(pk__in=stale).delete()
