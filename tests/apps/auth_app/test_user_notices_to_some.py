"""A notice for some accounts: named by a rule, one message each, never more than approved.

Real database and Django's locmem mail backend. The notice is one of the test's own:
"your page" goes to accounts whose name begins with "reader".
"""

from __future__ import annotations

import smtplib
from copy import deepcopy
from io import StringIO

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.core.mail.backends.locmem import EmailBackend as LocmemBackend
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.infra.auth_app.models import UserNoticeDelivery
from apps.infra.auth_app.user_notices import send as notice_send
from apps.infra.auth_app.user_notices.registry import (
    NOTICES,
    Audience,
    Notice,
    page_url,
)

NOTICE = "your-page"
FOR_ALL = "terms-privacy-2026-12-30"
SEND = (
    NOTICE,
    "--its-audience",
    "--send",
    "--confirm",
    NOTICE,
    "--throttle-seconds",
    "0",
)

pytestmark = pytest.mark.django_db


class RefusingBackend(LocmemBackend):
    """Refuses everything (SMTP 550) and counts how often it was asked."""

    asked = 0

    def send_messages(self, messages):
        RefusingBackend.asked += 1
        raise smtplib.SMTPRecipientsRefused({messages[0].to[0]: (550, b"no")})


@pytest.fixture(autouse=True)
def _notice(settings, tmp_path):
    folder = tmp_path / "auth_app/emails/notice"
    folder.mkdir(parents=True)
    for kind in ("html", "txt"):
        (folder / f"your_page.{kind}").write_text(
            '{% extends "auth_app/emails/notice/base.' + kind + '" %}'
            "{% block content %}Your page: {{ page }}{% endblock %}"
        )
    templates = deepcopy(settings.TEMPLATES)
    templates[0]["DIRS"] = [str(tmp_path), *templates[0]["DIRS"]]
    settings.TEMPLATES = templates
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.SITE_URL = "https://hub.example.com"
    settings.SCITEX_HUB_MAIL_SEND_RETRIES = 0
    RefusingBackend.asked = 0
    mail.outbox = []
    NOTICES[NOTICE] = Notice(
        id=NOTICE,
        subject="Your page",
        template="your_page",
        context=dict,
        audience=Audience(
            addressed_to="the readers",
            accounts=lambda: User.objects.filter(username__startswith="reader"),
            gets=lambda user: not user.email.endswith("@no.example.com"),
        ),
        person=lambda user: {"page": page_url(user.username)},
        sample={"page": page_url("example-user")},
        groups={
            "off": Audience(
                addressed_to="the readers",
                accounts=lambda: User.objects.filter(username__startswith="reader"),
                switched_off=True,
            )
        },
    )
    yield
    del NOTICES[NOTICE]


@pytest.fixture(name="people")
def _people():
    def add(name, address, **more):
        return User.objects.create_user(username=name, email=address, **more)

    add("reader1", "one@example.com")
    add("reader2", "Two@Example.com")
    add("reader3", "three@no.example.com")  # the rule drops it
    add("reader4", "")  # no address
    add("reader5", "five@example.com", is_active=False, last_login=timezone.now())
    add("reader6", "six@example.com", is_active=False)
    add("reader7", "seven@qa.scitex.invalid")  # internal
    add("writer1", "writer@example.com")


def _run(*args) -> str:
    out = StringIO()
    call_command("send_user_notice", *args, stdout=out)
    return out.getvalue()


def _refused(*args) -> str:
    with pytest.raises(CommandError) as error:
        _run(*args)
    return str(error.value)


def test_only_the_accounts_of_the_rule_get_it(people):
    # Arrange
    # Act
    _run(*SEND, "--expect", "2")
    # Assert
    assert sorted(m.to[0] for m in mail.outbox) == [
        "one@example.com",
        "two@example.com",
    ]


def test_each_message_has_one_address_in_all_its_fields(people):
    # Arrange
    # Act
    _run(*SEND, "--expect", "2")
    # Assert: To, CC and BCC together, as the server gets them.
    assert [
        (len(m.to), len(m.cc), len(m.bcc), len(m.recipients())) for m in mail.outbox
    ] == [(1, 0, 0, 1)] * 2


def test_each_gets_the_own_page_and_nobody_elses(people):
    # Arrange
    _run(*SEND, "--expect", "2")
    # Act
    seen = {
        m.to[0]: [
            [
                n
                for n in ("reader1", "reader2")
                if f"https://hub.example.com/{n}/" in part
            ]
            for part in (m.body, m.alternatives[0][0])
        ]
        for m in mail.outbox
    }
    # Assert
    assert seen == {
        "one@example.com": [["reader1"], ["reader1"]],
        "two@example.com": [["reader2"], ["reader2"]],
    }


def test_the_footer_says_for_whom_it_is(people):
    # Arrange
    # Act
    _run(*SEND, "--expect", "2")
    # Assert
    assert "This is an official notice to the readers." in mail.outbox[0].body


def test_the_dry_run_prints_counts_and_no_name_or_address(people):
    # Arrange
    # Act
    out = _run(NOTICE, "--its-audience")
    # Assert
    assert (
        "2 recipient(s), would send 2" in out,
        "switched-off accounts without mail 2 (signed in at least once 1)" in out,
        [word for word in ("reader", "@", "example.com") if word in out],
        mail.outbox,
        UserNoticeDelivery.objects.count(),
    ) == (True, True, [], [], 0)


def test_the_sending_prints_no_name_or_address(people):
    # Arrange
    # Act
    out = _run(*SEND, "--expect", "2")
    # Assert
    assert [word for word in ("reader", "@", "example.com") if word in out] == []


@pytest.mark.parametrize("approved", ["1", "3"])
def test_another_number_than_the_approved_one_sends_nothing(people, approved):
    # Arrange
    # Act
    said = _refused(*SEND, "--expect", approved)
    # Assert
    assert (f"2 recipient(s), {approved} expected" in said, mail.outbox) == (True, [])


def test_it_is_not_sent_without_the_approved_number(people):
    # Arrange
    # Act
    said = _refused(*SEND)
    # Assert
    assert ("--expect" in said, mail.outbox) == (True, [])


def test_a_notice_for_some_cannot_go_to_all(people):
    # Arrange
    # Act
    said = _refused(NOTICE, "--all-active-users", "--send", "--confirm", NOTICE)
    # Assert
    assert ("not for everyone" in said, mail.outbox) == (True, [])


def test_a_notice_for_all_has_no_audience(people):
    # Arrange
    # Act
    said = _refused(FOR_ALL, "--its-audience")
    # Assert
    assert "names no audience" in said


def test_a_second_run_sends_nothing_again(people):
    # Arrange
    _run(*SEND, "--expect", "2")
    # Act
    out = _run(*SEND, "--expect", "2")
    # Assert
    assert (len(mail.outbox), "already sent 2" in out) == (2, True)


def test_the_review_copy_shows_the_sample_page(people):
    # Arrange
    # Act
    _run(NOTICE, "--to", "reviewer@example.com")
    # Assert
    assert ([m.to for m in mail.outbox], "/example-user/" in mail.outbox[0].body) == (
        [["reviewer@example.com"]],
        True,
    )


def test_a_server_that_refuses_ends_the_run(settings):
    # Arrange
    for n in range(8):
        User.objects.create_user(username=f"reader{n}", email=f"r{n}@example.com")
    settings.EMAIL_BACKEND = f"{__name__}.RefusingBackend"
    # Act
    report = notice_send.broadcast(NOTICE, dry_run=False, throttle_seconds=0)
    # Assert
    assert (report.stopped, report.failed, report.pending, RefusingBackend.asked) == (
        True,
        3,
        5,
        3,
    )


def test_it_waits_between_two_messages(people):
    # Arrange
    waits: list[float] = []
    # Act
    notice_send.broadcast(NOTICE, dry_run=False, sleep=waits.append)
    # Assert
    assert waits == [2.0]


def _send_group(*more, confirm=f"{NOTICE}:off"):
    return (NOTICE, "--its-audience", "--group", "off", "--send", "--confirm", confirm, "--throttle-seconds", "0", *more)


def test_a_further_group_is_left_out_until_it_is_named(people):
    # Arrange
    _run(*SEND, "--expect", "2")
    first = len(mail.outbox)
    # Act
    _run(*_send_group("--expect", "2"))
    # Assert
    assert (first, sorted(m.to[0] for m in mail.outbox[first:])) == (2, ["five@example.com", "six@example.com"])


@pytest.mark.parametrize(
    "wrong", [{"confirm": NOTICE}, {"more": ("--expect", "3")}, {"more": ()}], ids=["confirm", "number", "no number"]
)
def test_a_group_has_its_own_confirmation_and_number(people, wrong):
    # Arrange
    more = wrong.get("more", ("--expect", "2"))
    # Act
    _refused(*_send_group(*more, confirm=wrong.get("confirm", f"{NOTICE}:off")))
    # Assert
    assert mail.outbox == []


def test_who_got_it_does_not_get_it_again_in_another_group(people):
    # Arrange: switched off after the letter.
    _run(*SEND, "--expect", "2")
    User.objects.filter(username="reader1").update(is_active=False)
    mail.outbox = []
    # Act
    out = _run(*_send_group("--expect", "3"))
    # Assert
    assert (sorted(m.to[0] for m in mail.outbox), "already sent 1" in out) == (["five@example.com", "six@example.com"], True)


# EOF
