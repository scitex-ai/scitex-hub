"""Mail on a NEW fingerprint or a REGRESSION, plus the daily digest.

Routing follows the 2026-11-27 mail policy: system/ops alerts go From
``SERVER_EMAIL`` (no-reply@) To ``ADMINS`` (dev@). This replaces the
one-mail-per-error ``mail_admins`` rail.

* Repeats of a known group never mail; ignored groups never mail.
* Immediate mails are capped at ``ERRORS_NOTIFY_PER_HOUR`` (20) across all
  processes. Anything over the cap still appears in the next digest.
* ``ERRORS_NOTIFY_ENABLED`` defaults to ``not DEBUG`` -- the same single gate
  ``require_debug_false`` gave the old rail, so developer machines do not mail.
* Bodies carry only already-scrubbed fields.
"""

from __future__ import annotations

import time
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from .models import ErrorGroup

SUBJECT_PREFIX = "[SciTeX Hub errors]"
STACK_LINES_IN_MAIL = 40


def enabled() -> bool:
    return bool(getattr(settings, "ERRORS_NOTIFY_ENABLED", not settings.DEBUG))


def recipients() -> list[str]:
    return [address for _name, address in getattr(settings, "ADMINS", [])]


def group_url(group: ErrorGroup) -> str:
    try:
        path = reverse("errors_app:detail", args=[group.pk])
    except NoReverseMatch:
        path = f"/staff/errors/{group.pk}/"
    return getattr(settings, "SITE_URL", "").rstrip("/") + path


def _within_hourly_cap() -> bool:
    cap = int(getattr(settings, "ERRORS_NOTIFY_PER_HOUR", 20))
    key = f"errors-app:notify:{int(time.time() // 3_600)}"
    try:
        cache.add(key, 0, timeout=7_200)
        return cache.incr(key) <= cap
    except Exception:
        return True


def _send(subject: str, body: str) -> bool:
    to = recipients()
    if not to:
        return False
    sent = send_mail(
        subject[:200],
        body,
        settings.SERVER_EMAIL,
        to,
        fail_silently=True,
    )
    return bool(sent)


def notify(kind: str, group: ErrorGroup, event: dict) -> bool:
    """Send the immediate mail for ``kind`` ("new" / "regression")."""
    if not enabled() or group.status == ErrorGroup.Status.IGNORED:
        return False
    if not _within_hourly_cap():
        return False
    label = "NEW" if kind == "new" else "REGRESSION"
    stack = "\n".join(
        (event.get("stacktrace") or "").splitlines()[-STACK_LINES_IN_MAIL:]
    )
    lines = [
        f"{label}: {group.title}",
        "",
        f"Group:     {group_url(group)}",
        f"Source:    {group.source}  ({group.logger_name})",
        f"Culprit:   {group.culprit}",
        f"Count:     {group.count}  (users: {group.user_count})",
        f"First:     {group.first_seen:%Y-%m-%d %H:%M:%S %Z}  ({group.first_release})",
        f"Last:      {group.last_seen:%Y-%m-%d %H:%M:%S %Z}  ({group.last_release})",
    ]
    if event.get("request_path"):
        lines.append(
            f"Request:   {event.get('request_method', '')} {event['request_path']}"
        )
    if kind == "regression":
        lines.append("")
        lines.append(
            f"This group was resolved{f' at {group.resolved_at:%Y-%m-%d %H:%M %Z}' if group.resolved_at else ''} "
            "and has occurred again; it is open again."
        )
    if stack:
        lines += ["", stack]
    lines += [
        "",
        "Repeats of this group do not mail again. Daily digest: 08:00 JST.",
    ]
    return _send(f"{SUBJECT_PREFIX} {label}: {group.title}", "\n".join(lines))


def build_digest(now=None) -> tuple[str, str] | None:
    """(subject, body) for the last 24 h, or None when there is nothing to say."""
    now = now or timezone.now()
    since = now - timedelta(hours=24)
    live = ErrorGroup.objects.exclude(status=ErrorGroup.Status.IGNORED)
    new = list(live.filter(first_seen__gte=since).order_by("-count")[:25])
    regressed = list(live.filter(regressed_at__gte=since).order_by("-last_seen")[:25])
    active = list(live.filter(last_seen__gte=since).order_by("-count")[:10])
    if not (new or regressed or active):
        return None
    open_total = ErrorGroup.objects.filter(status=ErrorGroup.Status.OPEN).count()

    def row(g: ErrorGroup) -> str:
        return f"  [{g.count:>7}] {g.title[:110]}\n            {group_url(g)}"

    parts = [f"Error digest {since:%Y-%m-%d %H:%M} - {now:%Y-%m-%d %H:%M} UTC", ""]
    parts += [f"New groups ({len(new)}):"] + [row(g) for g in new] + [""]
    parts += [f"Regressed ({len(regressed)}):"] + [row(g) for g in regressed] + [""]
    parts += ["Most frequent active groups (total count):"] + [row(g) for g in active]
    parts += ["", f"Open groups in total: {open_total}"]
    subject = (
        f"{SUBJECT_PREFIX} Daily digest: {len(new)} new, {len(regressed)} regressed, "
        f"{len(active)} active"
    )
    return subject, "\n".join(parts)


def send_digest(now=None) -> bool:
    if not enabled():
        return False
    digest = build_digest(now)
    if digest is None:
        return False
    return _send(*digest)
