"""Send a notice: one review copy, or the throttled, idempotent broadcast.

Both go From ``DEFAULT_FROM_EMAIL`` (no-reply@) with Reply-To set to the public
contact address, through ``mail_delivery.deliver`` (retry on transient errors,
a ``MailDeliveryAttempt`` row per outcome), and both write a
``UserNoticeDelivery`` row per address.

Idempotency: before each send the broadcast CLAIMS the (notice, address) row
(``sending``), so two concurrent runs cannot both mail one person, and a rerun
skips every address already ``sent``. A ``failed`` row is retried by the next
run. A row left at ``sending`` (the process died mid-send) is never retried
automatically -- the mail may have gone out -- and is reported as ``stuck``.

A notice with an audience (``registry.Audience``) goes to the accounts of that rule
only, one message per account. The number of recipients that was approved can be
given (``expect``): nothing is sent when it is another one. A run ends after
:data:`FAILURES_IN_A_ROW` failed sends in a row: a server that refuses us does not get
the rest of the list.
"""

from __future__ import annotations

import time
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.infra.auth_app.internal_accounts import exclude_internal
from apps.infra.auth_app.mail_delivery import DeliveryResult, deliver

from .models import UserNoticeDelivery
from .registry import (
    BRAND_MARK_CID,
    RenderedNotice,
    brand_mark_path,
    contact_email,
    get_notice,
    render_notice,
)

#: ``MailDeliveryAttempt.purpose`` for notice mail.
PURPOSE = "notice"
#: Seconds between two broadcast sends, unless the caller says otherwise.
DEFAULT_THROTTLE_SECONDS = 2.0
#: This many failed sends in a row end the run.
FAILURES_IN_A_ROW = 3


class UnexpectedCount(ValueError):
    """The rule finds another number of recipients than was approved."""


class NoticeMessage(EmailMultiAlternatives):
    """HTML + text, with the brand mark inside the HTML part.

    Structure: multipart/alternative [text/plain, multipart/related [text/html,
    image/png (Content-ID)]], the layout mail clients expect for an inline
    image.

    Built with the ``email.mime`` classes on whatever message Django returns,
    because that differs by Django version: 5.2 (production) returns a
    ``SafeMIMEMultipart`` from a ``message()`` that takes no arguments, 6.x a
    stdlib ``EmailMessage`` from ``message(*, policy=...)``. Both are
    ``email.message.Message`` trees whose payload is a list of parts, so the
    HTML part is swapped for a related container in the same way on both, using
    the returned message's own policy.
    """

    def message(self, *args, **kwargs):
        msg = super().message(*args, **kwargs)
        parts = msg.get_payload()
        index = next(
            i for i, part in enumerate(parts) if part.get_content_type() == "text/html"
        )
        related = MIMEMultipart("related", policy=msg.policy)
        related.attach(parts[index])
        mark = MIMEImage(
            brand_mark_path().read_bytes(), "png", policy=msg.policy
        )
        mark["Content-ID"] = f"<{BRAND_MARK_CID}>"
        mark.add_header("Content-Disposition", "inline", filename="scitex.png")
        related.attach(mark)
        parts[index] = related
        return msg


def build_message(rendered: RenderedNotice, to: str) -> NoticeMessage:
    message = NoticeMessage(
        subject=rendered.subject,
        body=rendered.text,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[to],
        reply_to=[contact_email()],
    )
    message.attach_alternative(rendered.html, "text/html")
    return message


def _send(rendered: RenderedNotice, to: str) -> DeliveryResult:
    return deliver(
        lambda: build_message(rendered, to).send(fail_silently=False),
        purpose=PURPOSE,
        recipient=to,
    )


def send_demo(notice_id: str, to: str) -> DeliveryResult:
    """Send ONE review copy to ``to``. Recorded as a demo: the address is not
    marked as notified, so it never shortens a later broadcast."""
    address = (to or "").strip()
    if "@" not in address:
        raise ValueError(f"not an email address: {to!r}")
    rendered = render_notice(notice_id)
    result = _send(rendered, address)
    UserNoticeDelivery.objects.create(
        notice_id=notice_id,
        email=address.lower(),
        is_demo=True,
        status=(
            UserNoticeDelivery.STATUS_SENT
            if result.ok
            else UserNoticeDelivery.STATUS_FAILED
        ),
        reason=result.reason[:64],
        sent_at=timezone.now() if result.ok else None,
    )
    return result


def _accounts(audience):
    """The accounts of an audience (None: all), switched off or not, oldest first."""
    users = audience.accounts() if audience else get_user_model().objects.all()
    users = exclude_internal(users.exclude(email="").exclude(email__isnull=True))
    for user in users.order_by("id").iterator():
        if audience is None or audience.gets(user):
            yield user


def recipients(
    notice_id: str | None = None, group: str | None = None
) -> Iterator[tuple[str, object]]:
    """``(address, user)`` for every active account the notice is for (all of them
    without an audience) that has an address, one per address (case-insensitive),
    oldest account first.

    ``is_active`` is the verified state: an account is activated only by a
    verified address (auth_app invariant I1, audited by
    ``cleanup_unverified_users --audit``), so active == verified.

    Internal accounts (visitor pool, QA throwaways, staff; see
    :mod:`apps.infra.auth_app.internal_accounts`) are never recipients: they
    are not the researchers a notice is addressed to.

    ``group``: another audience of the notice; it may be the switched-off accounts.
    """
    seen: set[str] = set()
    audience = get_notice(notice_id).audience_of(group) if notice_id else None
    wanted = not (audience and audience.switched_off)
    for user in _accounts(audience):
        if user.is_active != wanted:
            continue
        address = user.email.strip().lower()
        if "@" not in address or address in seen:
            continue
        seen.add(address)
        yield address, user


@dataclass
class BroadcastReport:
    notice_id: str
    dry_run: bool
    recipients: int = 0
    already_sent: int = 0
    stuck: int = 0
    pending: int = 0
    sent: int = 0
    failed: int = 0
    #: Accounts of the audience that are switched off: they get no mail.
    switched_off: int = 0
    #: Those of them that were signed in at least once.
    switched_off_used: int = 0
    #: The run ended early: too many failed sends in a row.
    stopped: bool = False
    failed_reasons: dict = field(default_factory=dict)

    def summary(self) -> str:
        verb = "would send" if self.dry_run else "sent"
        count = self.pending if self.dry_run else self.sent
        parts = [
            f"{self.notice_id}: {self.recipients} recipient(s)",
            f"{verb} {count}",
            f"already sent {self.already_sent}",
        ]
        if not self.dry_run:
            parts.append(f"failed {self.failed}")
        if self.stuck:
            parts.append(f"stuck (sending) {self.stuck}")
        if self.switched_off:
            parts.append(
                f"switched-off accounts without mail {self.switched_off} "
                f"(signed in at least once {self.switched_off_used})"
            )
        if self.stopped:
            parts.append(
                f"STOPPED after {FAILURES_IN_A_ROW} failures in a row, "
                f"not tried {self.pending}"
            )
        return ", ".join(parts)


def _claim(
    notice_id: str, address: str, user, existing
) -> Optional[UserNoticeDelivery]:
    """Mark (notice, address) as ``sending``; None when another run holds it."""
    if existing is not None:
        claimed = UserNoticeDelivery.objects.filter(
            pk=existing.pk, status=UserNoticeDelivery.STATUS_FAILED
        ).update(status=UserNoticeDelivery.STATUS_SENDING, reason="")
        if not claimed:
            return None
        existing.refresh_from_db()
        return existing
    try:
        with transaction.atomic():
            return UserNoticeDelivery.objects.create(
                notice_id=notice_id,
                email=address,
                user=user,
                is_demo=False,
                status=UserNoticeDelivery.STATUS_SENDING,
            )
    except IntegrityError:
        return None


def broadcast(
    notice_id: str,
    *,
    dry_run: bool = True,
    throttle_seconds: float = DEFAULT_THROTTLE_SECONDS,
    limit: Optional[int] = None,
    expect: Optional[int] = None,
    group: Optional[str] = None,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] = lambda line: None,
) -> BroadcastReport:
    """Send the notice to every active account it is for and not yet sent it.

    Dry run by default. With ``expect``, :class:`UnexpectedCount` is raised before
    anything is sent when the number of recipients is another one. ``limit`` caps the number of sends in this run (the
    rest are picked up by the next run). ``throttle_seconds`` is waited
    between two sends.
    """
    report = BroadcastReport(notice_id=notice_id, dry_run=dry_run)
    people = list(recipients(notice_id, group))
    audience = get_notice(notice_id).audience_of(group)
    report.recipients = len(people)
    if audience and not audience.switched_off:
        off = [user for user in _accounts(audience) if not user.is_active]
        report.switched_off = len(off)
        report.switched_off_used = sum(user.last_login is not None for user in off)
    if expect is not None and expect != len(people):
        raise UnexpectedCount(
            f"{len(people)} recipient(s), {expect} expected: nothing was sent."
        )
    attempted = failures = 0
    for address, user in people:
        existing = UserNoticeDelivery.objects.filter(
            notice_id=notice_id, email=address, is_demo=False
        ).first()
        if existing is not None and existing.status == UserNoticeDelivery.STATUS_SENT:
            report.already_sent += 1
            continue
        if (
            existing is not None
            and existing.status == UserNoticeDelivery.STATUS_SENDING
        ):
            report.stuck += 1
            continue
        if dry_run:
            report.pending += 1
            continue
        if report.stopped or (limit is not None and attempted >= limit):
            report.pending += 1
            continue
        rendered = render_notice(notice_id, user=user)
        row = _claim(notice_id, address, user, existing)
        if row is None:
            report.stuck += 1
            continue
        if attempted:
            sleep(throttle_seconds)
        attempted += 1
        result = _send(rendered, address)
        row.status = (
            UserNoticeDelivery.STATUS_SENT
            if result.ok
            else UserNoticeDelivery.STATUS_FAILED
        )
        row.reason = result.reason[:64]
        row.sent_at = timezone.now() if result.ok else None
        row.save(update_fields=["status", "reason", "sent_at"])
        if result.ok:
            report.sent += 1
            failures = 0
        else:
            failures += 1
            report.stopped = failures >= FAILURES_IN_A_ROW
            report.failed += 1
            report.failed_reasons[result.reason] = (
                report.failed_reasons.get(result.reason, 0) + 1
            )
        progress(f"{attempted}: {row.status}")
    return report
