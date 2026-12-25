#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Official notices to users: the branded template, the review copy, the broadcast.

What these pin (operator decision 2026-12-16 on announcing the new Terms of Use
and Privacy Policy before switching them on):

* the notice states the effective date from ``legal_v2.EFFECTIVE_DATE``, links
  to the new texts at URLs anyone can open BEFORE the flag flips, carries the
  early-access note and the contact address, in Japanese and English, as HTML
  and plain text, From no-reply@ with Reply-To the contact address;
* ``--to`` sends exactly ONE copy, to that address only, and never marks the
  address as notified;
* the broadcast is a dry run unless ``--send --confirm <id>``; it reaches every
  active account once (case-insensitive), skips inactive and address-less
  accounts, never mails an address twice for one notice id, retries failures
  on the next run, and waits between sends.

Real database, Django's locmem mail backend (its outbox), disposable
example.com addresses only.
"""

from __future__ import annotations

import email
import email.policy
import smtplib
from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.core import mail
from django.core.mail.backends.locmem import EmailBackend as LocmemBackend
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory, override_settings

from apps.infra.auth_app.models import UserNoticeDelivery
from apps.infra.auth_app.user_notices import send as notice_send
from apps.infra.auth_app.user_notices.registry import NOTICES, render_notice
from apps.infra.public_app import legal_v2
from apps.infra.public_app.views.legal import privacy_upcoming, terms_upcoming

NOTICE = "terms-privacy-2026-12-30"
LOCMEM = "django.core.mail.backends.locmem.EmailBackend"
REFUSING = f"{__name__}.RefusingRecipientBackend"
SITE = "https://hub.example.com"
REVIEWER = "reviewer@example.com"
BROADCAST = (
    NOTICE,
    "--all-active-users",
    "--send",
    "--confirm",
    NOTICE,
    "--throttle-seconds",
    "0",
)

pytestmark = pytest.mark.django_db


class RefusingRecipientBackend(LocmemBackend):
    """Permanently refuses the listed recipients (SMTP 550), delivers the rest."""

    refused: set[str] = set()

    def send_messages(self, messages):
        for message in messages:
            if set(message.to) & RefusingRecipientBackend.refused:
                raise smtplib.SMTPRecipientsRefused(
                    {message.to[0]: (550, b"no such mailbox")}
                )
        return super().send_messages(messages)


@pytest.fixture(autouse=True)
def _locmem(settings):
    settings.EMAIL_BACKEND = LOCMEM
    settings.SITE_URL = SITE
    settings.SCITEX_HUB_MAIL_SEND_RETRIES = 0
    RefusingRecipientBackend.refused = set()
    mail.outbox = []


def _user(name: str, email: str, *, active: bool = True) -> User:
    return User.objects.create_user(
        username=name, email=email, password=None, is_active=active
    )


def _send(*args) -> str:
    out = StringIO()
    call_command("send_user_notice", *args, stdout=out)
    return out.getvalue()


def _try_send(*args) -> CommandError | None:
    """Run the command; return the CommandError it raised, or None."""
    try:
        _send(*args)
    except CommandError as exc:
        return exc
    return None


def _recipients() -> list[str]:
    return sorted(address for message in mail.outbox for address in message.to)


# -- the template ---------------------------------------------------------------


@pytest.mark.parametrize("part", ["html", "text"])
@pytest.mark.parametrize("date_text", ["December 30, 2026"])
def test_notice_states_the_effective_date(part: str, date_text: str) -> None:
    # Arrange
    rendered = render_notice(NOTICE)
    # Act
    body = getattr(rendered, part)
    # Assert
    assert date_text in body


def test_effective_date_is_the_announced_one() -> None:
    # Arrange
    announced = "2026-12-30"
    # Act
    effective = legal_v2.EFFECTIVE_DATE.isoformat()
    # Assert
    assert effective == announced


@pytest.mark.parametrize("part", ["html", "text"])
@pytest.mark.parametrize(
    "path",
    ["/terms/upcoming/", "/privacy/upcoming/"],
)
def test_notice_links_to_the_advance_copies_absolutely(part: str, path: str) -> None:
    # Arrange
    url = f"{SITE}{path}"
    # Act
    body = getattr(render_notice(NOTICE), part)
    # Assert
    assert url in body


@pytest.mark.parametrize("part", ["html", "text"])
@pytest.mark.parametrize(
    "phrase",
    ["early access (alpha/beta)", "No one has paid for it yet"],
)
def test_notice_carries_the_early_access_note(part: str, phrase: str) -> None:
    # Arrange
    rendered = render_notice(NOTICE)
    # Act
    body = getattr(rendered, part)
    # Assert
    assert phrase in body


@pytest.mark.parametrize("part", ["html", "text"])
def test_notice_names_the_contact_address(part: str) -> None:
    # Arrange
    contact = settings.COMPANY_CONTACT_EMAIL
    # Act
    body = getattr(render_notice(NOTICE), part)
    # Assert
    assert contact in body


def test_notice_header_shows_the_inline_brand_mark() -> None:
    # Arrange
    icon = 'src="cid:scitex-mark@scitex.ai"'
    # Act
    rendered = render_notice(NOTICE)
    # Assert
    assert icon in rendered.html


def test_sent_notice_carries_the_brand_mark_inline() -> None:
    # Arrange
    _send(NOTICE, "--to", REVIEWER)
    # Act
    parts = [
        (part.get("Content-ID"), part.get_content_type())
        for part in mail.outbox[0].message().walk()
        if part.get("Content-ID")
    ]
    # Assert
    assert parts == [("<scitex-mark@scitex.ai>", "image/png")]


def _tree(part) -> object:
    """The MIME layout as nested (content type, [children]) tuples."""
    if part.is_multipart():
        return (part.get_content_type(), [_tree(child) for child in part.get_payload()])
    return part.get_content_type()


def test_sent_notice_wire_format_nests_the_brand_mark_with_the_html() -> None:
    # Arrange -- parse the bytes an SMTP backend would put on the wire, the
    # path that raised TypeError on Django 5.2 when built with the 6.x API.
    _send(NOTICE, "--to", REVIEWER)
    wire = mail.outbox[0].message().as_bytes()
    # Act
    parsed = email.message_from_bytes(wire, policy=email.policy.default)
    # Assert
    assert _tree(parsed) == (
        "multipart/alternative",
        [
            "text/plain",
            ("multipart/related", ["text/html", "image/png"]),
        ],
    )


def test_sent_notice_brand_mark_is_an_inline_png_with_its_content_id() -> None:
    # Arrange
    _send(NOTICE, "--to", REVIEWER)
    wire = mail.outbox[0].message().as_bytes()
    # Act
    parsed = email.message_from_bytes(wire, policy=email.policy.default)
    image = next(p for p in parsed.walk() if p.get_content_type() == "image/png")
    # Assert
    assert (
        image["Content-ID"],
        image.get_content_disposition(),
        image.get_content()[:8],
    ) == ("<scitex-mark@scitex.ai>", "inline", b"\x89PNG\r\n\x1a\n")


def test_render_to_preview_embeds_the_brand_mark(tmp_path) -> None:
    # Arrange
    target = tmp_path / "out"
    # Act
    _send(NOTICE, "--render-to", str(target))
    # Assert
    assert 'src="data:image/png;base64,' in (target / f"{NOTICE}.html").read_text()


def test_notice_text_is_plain_and_fully_rendered() -> None:
    # Arrange
    rendered = render_notice(NOTICE)
    # Act
    leftovers = [m for m in ("{{", "{%", "&amp;", "&lt;", "<") if m in rendered.text]
    # Assert
    assert leftovers == []


def test_notice_html_leaves_no_template_tag() -> None:
    # Arrange
    rendered = render_notice(NOTICE)
    # Act
    leftovers = [m for m in ("{{", "{%") if m in rendered.html]
    # Assert
    assert leftovers == []


def test_unknown_notice_is_refused() -> None:
    # Arrange
    args = ("no-such-notice", "--to", REVIEWER)
    # Act
    error = _try_send(*args)
    # Assert
    assert "Unknown notice" in str(error)


def test_unknown_notice_sends_nothing() -> None:
    # Arrange
    args = ("no-such-notice", "--to", REVIEWER)
    # Act
    _try_send(*args)
    # Assert
    assert mail.outbox == []


# -- the advance copies of the new texts ----------------------------------------


def _anonymous_get(view, lang: str = "ja"):
    request = RequestFactory().get("/x/upcoming/", {"lang": lang})
    request.user = AnonymousUser()
    return view(request)


@pytest.mark.parametrize("view", [terms_upcoming, privacy_upcoming])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_advance_copy_shows_the_new_text_to_anyone_while_the_flag_is_off(
    view,
) -> None:
    # Arrange
    marker = 'data-legal-v2="'
    # Act
    html = _anonymous_get(view).content.decode()
    # Assert
    assert marker in html


@pytest.mark.parametrize("view", [terms_upcoming, privacy_upcoming])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_advance_copy_states_the_effective_date(view) -> None:
    # Arrange
    marker = 'data-legal-upcoming="2026-12-30"'
    # Act
    html = _anonymous_get(view).content.decode()
    # Assert
    assert marker in html


@pytest.mark.parametrize("view", [terms_upcoming, privacy_upcoming])
@override_settings(LEGAL_PAGES_V2_ENABLED=False)
def test_advance_copy_is_not_labelled_a_staff_preview(view) -> None:
    # Arrange
    marker = "data-legal-preview"
    # Act
    html = _anonymous_get(view).content.decode()
    # Assert
    assert marker not in html


@pytest.mark.parametrize(
    ("view", "target"),
    [(terms_upcoming, "/terms/?lang=en"), (privacy_upcoming, "/privacy/?lang=en")],
)
@override_settings(LEGAL_PAGES_V2_ENABLED=True)
def test_advance_copy_redirects_once_the_flag_is_on(view, target) -> None:
    # Arrange
    lang = "en"
    # Act
    response = _anonymous_get(view, lang)
    # Assert
    assert (response.status_code, response["Location"]) == (302, target)


@pytest.mark.parametrize(
    ("document", "lang", "date_text"),
    [
        ("terms", "ja", "2026年12月30日"),
        ("terms", "en", "December 30, 2026"),
        ("privacy", "ja", "2026年12月30日"),
        ("privacy", "en", "December 30, 2026"),
    ],
)
def test_documents_apply_from_the_effective_date(
    document: str, lang: str, date_text: str
) -> None:
    # Arrange
    source = legal_v2.render_markdown_source(document, lang)
    # Act
    supplementary = source.strip().splitlines()[-1]
    # Assert
    assert date_text in supplementary


# -- the review copy (--to) -----------------------------------------------------


def test_review_copy_goes_to_that_one_address_only() -> None:
    # Arrange
    _user("alice", "alice@example.com")
    _user("bob", "bob@example.com")
    # Act
    _send(NOTICE, "--to", REVIEWER)
    # Assert
    assert [m.to for m in mail.outbox] == [[REVIEWER]]


def test_review_copy_comes_from_no_reply() -> None:
    # Arrange
    sender = settings.DEFAULT_FROM_EMAIL
    # Act
    _send(NOTICE, "--to", REVIEWER)
    # Assert
    assert mail.outbox[0].from_email == sender


def test_review_copy_replies_reach_the_contact_address() -> None:
    # Arrange
    contact = settings.COMPANY_CONTACT_EMAIL
    # Act
    _send(NOTICE, "--to", REVIEWER)
    # Assert
    assert mail.outbox[0].reply_to == [contact]


def test_review_copy_carries_the_notice_subject() -> None:
    # Arrange
    subject = NOTICES[NOTICE].subject
    # Act
    _send(NOTICE, "--to", REVIEWER)
    # Assert
    assert mail.outbox[0].subject == subject


def test_review_copy_has_an_html_part() -> None:
    # Arrange
    html = render_notice(NOTICE).html
    # Act
    _send(NOTICE, "--to", REVIEWER)
    # Assert
    assert mail.outbox[0].alternatives == [(html, "text/html")]


def test_review_copy_has_the_plain_text_body() -> None:
    # Arrange
    text = render_notice(NOTICE).text
    # Act
    _send(NOTICE, "--to", REVIEWER)
    # Assert
    assert mail.outbox[0].body == text


def test_review_copy_is_recorded_as_a_demo() -> None:
    # Arrange
    address = REVIEWER
    # Act
    _send(NOTICE, "--to", address)
    # Assert
    assert list(UserNoticeDelivery.objects.values_list("email", "is_demo")) == [
        (address, True)
    ]


def test_review_copy_never_marks_the_address_as_notified() -> None:
    # Arrange
    _user("reviewer", REVIEWER)
    _send(NOTICE, "--to", REVIEWER)
    mail.outbox = []
    # Act
    _send(*BROADCAST)
    # Assert
    assert _recipients() == [REVIEWER]


# -- the broadcast --------------------------------------------------------------


def test_broadcast_without_send_reports_a_dry_run() -> None:
    # Arrange
    _user("alice", "alice@example.com")
    # Act
    out = _send(NOTICE, "--all-active-users")
    # Assert
    assert "DRY RUN (nothing sent)" in out and "would send 1" in out


def test_broadcast_dry_run_sends_and_records_nothing() -> None:
    # Arrange
    _user("alice", "alice@example.com")
    # Act
    _send(NOTICE, "--all-active-users")
    # Assert
    assert (len(mail.outbox), UserNoticeDelivery.objects.count()) == (0, 0)


def test_broadcast_send_needs_the_notice_id_confirmed() -> None:
    # Arrange
    _user("alice", "alice@example.com")
    # Act
    error = _try_send(NOTICE, "--all-active-users", "--send", "--confirm", "yes")
    # Assert
    assert (error is not None, mail.outbox) == (True, [])


def test_broadcast_reaches_each_active_address_once() -> None:
    # Arrange
    _user("alice", "Alice@Example.com")
    _user("bob", "bob@example.com")
    _user("gone", "gone@example.com", active=False)
    _user("nomail", "")
    # Act
    _send(*BROADCAST)
    # Assert
    assert _recipients() == ["alice@example.com", "bob@example.com"]


def test_broadcast_is_idempotent_per_notice_id() -> None:
    # Arrange
    _user("alice", "alice@example.com")
    _send(*BROADCAST)
    mail.outbox = []
    # Act
    out = _send(*BROADCAST)
    # Assert
    assert (mail.outbox, "already sent 1" in out) == ([], True)


def test_broadcast_limit_leaves_the_rest_for_the_next_run() -> None:
    # Arrange
    for i in range(3):
        _user(f"u{i}", f"u{i}@example.com")
    _send(*BROADCAST, "--limit", "2")
    first = len(mail.outbox)
    # Act
    _send(*BROADCAST)
    # Assert
    assert (first, len(mail.outbox)) == (2, 3)


def test_failed_send_is_recorded_as_failed(settings) -> None:
    # Arrange
    _user("bob", "bob@example.com")
    settings.EMAIL_BACKEND = REFUSING
    RefusingRecipientBackend.refused = {"bob@example.com"}
    # Act
    _try_send(*BROADCAST)
    # Assert
    assert UserNoticeDelivery.objects.get(email="bob@example.com").status == (
        UserNoticeDelivery.STATUS_FAILED
    )


def test_failed_send_makes_the_command_fail(settings) -> None:
    # Arrange
    _user("bob", "bob@example.com")
    settings.EMAIL_BACKEND = REFUSING
    RefusingRecipientBackend.refused = {"bob@example.com"}
    # Act
    error = _try_send(*BROADCAST)
    # Assert
    assert "1 send(s) failed" in str(error)


def test_failed_send_is_retried_by_the_next_run(settings) -> None:
    # Arrange
    _user("alice", "alice@example.com")
    _user("bob", "bob@example.com")
    settings.EMAIL_BACKEND = REFUSING
    RefusingRecipientBackend.refused = {"bob@example.com"}
    _try_send(*BROADCAST)
    RefusingRecipientBackend.refused = set()
    mail.outbox = []
    # Act
    _send(*BROADCAST)
    # Assert
    assert _recipients() == ["bob@example.com"]


def test_an_address_stuck_mid_send_is_not_mailed_again() -> None:
    # Arrange
    user = _user("alice", "alice@example.com")
    UserNoticeDelivery.objects.create(
        notice_id=NOTICE,
        email="alice@example.com",
        user=user,
        status=UserNoticeDelivery.STATUS_SENDING,
    )
    # Act
    out = _send(*BROADCAST)
    # Assert
    assert (mail.outbox, "stuck (sending) 1" in out) == ([], True)


def test_broadcast_waits_between_sends() -> None:
    # Arrange
    for i in range(3):
        _user(f"u{i}", f"u{i}@example.com")
    waits: list[float] = []
    # Act
    notice_send.broadcast(
        NOTICE, dry_run=False, throttle_seconds=1.5, sleep=waits.append
    )
    # Assert
    assert waits == [1.5, 1.5]


@pytest.mark.parametrize(
    ("suffix", "start"), [(".html", "<!DOCTYPE html>"), (".txt", "Subject: ")]
)
def test_render_to_writes_the_bodies_without_sending(
    tmp_path, suffix: str, start: str
) -> None:
    # Arrange
    target = tmp_path / "out"
    # Act
    _send(NOTICE, "--render-to", str(target))
    # Assert
    assert (target / f"{NOTICE}{suffix}").read_text().startswith(start) and not (
        mail.outbox
    )
