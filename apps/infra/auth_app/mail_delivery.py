#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Send account mail with a retry, and keep a durable record of every outcome.

WHY (scitex-hub#1234 follow-up, 2026-12-04). From 2026-08 to 2026-11 no prod
sign-up finished email verification, because the SMTP login was refused. The
send failures were written only to a log file, and the prod log directory is
replaced on every rebuild: on 2026-12-04 it held one day of history. So the
question "were verification mails being sent in August?" could not be answered
from the deployment at all. It had to be inferred from the funnel.

This module closes that gap in three ways:

1. ``deliver()`` retries a send that failed for a TRANSIENT reason (timeout,
   dropped connection, SMTP 4xx). A permanent refusal (SMTP 5xx, such as 535
   "login refused" or 550 "no such mailbox") is not retried: retrying cannot fix
   it and would only add latency to the signup request.
2. Every outcome, success or failure, becomes a ``MailDeliveryAttempt`` row with
   a reason class and SMTP code. The row never stores the address, only its
   domain, so it is safe to keep and to count.
3. ``probe_and_record()`` runs the no-send login probe from ``mail_health`` and
   records it the same way. Celery beat runs it hourly, so a refused login shows
   up within an hour instead of when the funnel report is next read.

Rows are for counting and diagnosis: ``manage.py check_mail_delivery`` prints
the recent counts and fails when the most recent real send failed.
"""

from __future__ import annotations

import logging
import smtplib
import socket
import time
from dataclasses import dataclass
from typing import Callable, Optional

from apps.infra.auth_app import mail_backend
from apps.infra.auth_app.internal_accounts import is_internal_email

logger = logging.getLogger(__name__)

__all__ = [
    "DeliveryResult",
    "SUPPRESSED_INTERNAL",
    "classify_send_error",
    "deliver",
    "probe_and_record",
    "recent_summary",
]

#: Extra tries after the first one, for transient failures only. Kept small:
#: the send runs inside the signup request, and each try can take up to
#: EMAIL_TIMEOUT seconds.
DEFAULT_RETRIES = 1
#: Seconds to wait before retry n (n = 1, 2, ...) is ``backoff * n``.
DEFAULT_BACKOFF_SECONDS = 1.0
#: ``DeliveryResult.reason`` when the recipient is on an internal domain.
SUPPRESSED_INTERNAL = "not sent: internal domain"


@dataclass(frozen=True)
class DeliveryResult:
    """Outcome of ``deliver()``. ``reason`` is safe to show: no credentials."""

    ok: bool
    reason: str
    smtp_code: Optional[int]
    tries: int


def classify_send_error(exc: BaseException) -> tuple[bool, str, Optional[int]]:
    """Return ``(transient, reason, smtp_code)`` for an exception from a send.

    ``reason`` names the exception class (and the stage for SMTP errors), never
    the server's free-text reply, which can echo the account name.
    """
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return False, "login refused", exc.smtp_code
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = [c for c, _ in (exc.recipients or {}).values()]
        code = codes[0] if codes else None
        return bool(code and 400 <= code < 500), "recipient refused", code
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return 400 <= exc.smtp_code < 500, "sender refused", exc.smtp_code
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return True, "server disconnected", None
    if isinstance(exc, smtplib.SMTPResponseException):
        return 400 <= exc.smtp_code < 500, "smtp error", exc.smtp_code
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return True, "timeout", None
    if isinstance(exc, OSError):
        # DNS failure, connection refused, TLS failure: all may clear up.
        return True, f"connect failed ({type(exc).__name__})", None
    return False, f"error ({type(exc).__name__})", None


def _setting(name: str, default):
    from django.conf import settings

    return getattr(settings, name, default)


def _record(
    *, purpose: str, recipient: str, ok: bool, reason: str, code, tries: int
) -> None:
    """Write one MailDeliveryAttempt row. A failed write never breaks a send."""
    try:
        from apps.infra.auth_app.models import MailDeliveryAttempt

        MailDeliveryAttempt.objects.create(
            purpose=(purpose or "")[:32],
            ok=ok,
            reason=(reason or "")[:64],
            smtp_code=code,
            tries=tries,
            recipient_domain=(recipient or "").rpartition("@")[2].lower()[:255],
        )
    except Exception as exc:  # noqa: BLE001 -- the record is secondary to the mail
        logger.error("Could not record a mail delivery attempt: %s", type(exc).__name__)


def deliver(
    send: Callable[[], int],
    *,
    purpose: str,
    recipient: str,
    retries: Optional[int] = None,
    backoff_seconds: Optional[float] = None,
    sleep: Callable[[float], None] = time.sleep,
) -> DeliveryResult:
    """Call ``send()`` (returns the number of messages sent), retrying on
    transient failures, and record the final outcome.

    Never raises for a delivery failure: the caller gets ``ok=False`` with a
    reason, and the failure is logged at ERROR with that reason and the
    recipient's domain (not the address).
    """
    if retries is None:
        retries = int(_setting("SCITEX_HUB_MAIL_SEND_RETRIES", DEFAULT_RETRIES))
    if backoff_seconds is None:
        backoff_seconds = float(
            _setting("SCITEX_HUB_MAIL_SEND_BACKOFF_SECONDS", DEFAULT_BACKOFF_SECONDS)
        )
    domain = (recipient or "").rpartition("@")[2].lower()
    domain = domain.replace("\r", "").replace("\n", "")  # one line in the log
    if is_internal_email(recipient) or mail_backend.holds_back(recipient):
        # Visitor-pool and QA mailboxes do not exist (QA uses an RFC 2606
        # ``.invalid`` name): handing the message to SMTP could only bounce.
        # Nothing is sent and nothing is recorded as a send.
        logger.info("Mail for %s to %s not sent: no mailbox there", purpose, domain)
        return DeliveryResult(True, SUPPRESSED_INTERNAL, None, 0)
    reason, code = "backend accepted 0 messages", None
    tries = 0
    for tries in range(1, max(retries, 0) + 2):
        try:
            if send():
                _record(
                    purpose=purpose,
                    recipient=recipient,
                    ok=True,
                    reason="sent",
                    code=None,
                    tries=tries,
                )
                if tries > 1:
                    logger.warning(
                        "Mail for %s to a %s address sent on try %d",
                        purpose,
                        domain,
                        tries,
                    )
                return DeliveryResult(True, "sent", None, tries)
            transient, reason, code = False, "backend accepted 0 messages", None
        except Exception as exc:  # noqa: BLE001 -- classified and reported below
            transient, reason, code = classify_send_error(exc)
        if not transient or tries > retries:
            break
        logger.warning(
            "Mail for %s to a %s address failed (%s%s); retrying",
            purpose,
            domain,
            reason,
            f", SMTP {code}" if code else "",
        )
        sleep(backoff_seconds * tries)
    logger.error(
        "MAIL DELIVERY FAILED for %s to a %s address after %d tr%s: %s%s",
        purpose,
        domain,
        tries,
        "y" if tries == 1 else "ies",
        reason,
        f" (SMTP {code})" if code else "",
    )
    _record(
        purpose=purpose,
        recipient=recipient,
        ok=False,
        reason=reason,
        code=code,
        tries=tries,
    )
    return DeliveryResult(False, reason, code, tries)


def probe_and_record():
    """Run the no-send login probe and record it as a ``probe`` attempt."""
    from apps.infra.auth_app.mail_health import probe_mail_backend

    probe = probe_mail_backend()
    code = None
    if probe.detail.startswith("SMTP "):
        try:
            code = int(probe.detail.split()[1])
        except (IndexError, ValueError):
            code = None
    reason = "login ok" if probe.ok else f"{probe.stage}: {probe.detail or 'failed'}"
    _record(
        purpose="probe", recipient="", ok=probe.ok, reason=reason, code=code, tries=1
    )
    if not probe.ok:
        logger.critical(
            "MAIL BACKEND DOWN: %s. Verification codes cannot be delivered.",
            probe.summary(),
        )
    return probe


def is_down() -> bool:
    """Whether our own mail server is not taking mail right now.

    Read from the newest record (every send, and the probe once an hour). A
    refused recipient is about that address, not about us. Says nothing about
    any account, so every reader may be told.
    """
    from datetime import timedelta

    from django.utils import timezone

    from apps.infra.auth_app.models import MailDeliveryAttempt

    last = (
        MailDeliveryAttempt.objects.filter(
            created_at__gte=timezone.now() - timedelta(hours=2)
        )
        .exclude(reason="recipient refused")
        .order_by("-created_at", "-id")
        .first()
    )
    return last is not None and not last.ok


def recent_summary(hours: int = 24) -> dict:
    """Counts of recorded attempts in the last ``hours``, for the health check.

    Returns ``{"sent": n, "failed": n, "probe_failed": n, "last_send_ok": bool|None,
    "failed_reasons": {reason: n}}``. ``last_send_ok`` is None when no real send
    was recorded in the window.
    """
    from datetime import timedelta

    from django.db.models import Count
    from django.utils import timezone

    from apps.infra.auth_app.models import MailDeliveryAttempt

    since = timezone.now() - timedelta(hours=hours)
    rows = MailDeliveryAttempt.objects.filter(created_at__gte=since)
    sends = rows.exclude(purpose="probe")
    last = sends.order_by("-created_at", "-id").first()
    reasons = {
        r["reason"]: r["n"]
        for r in sends.filter(ok=False).values("reason").annotate(n=Count("id"))
    }
    return {
        "sent": sends.filter(ok=True).count(),
        "failed": sends.filter(ok=False).count(),
        "probe_failed": rows.filter(purpose="probe", ok=False).count(),
        "last_send_ok": None if last is None else last.ok,
        "failed_reasons": reasons,
    }


# EOF
