#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Internal accounts are neither mailed by a broadcast nor counted as users.

What these pin (operator decision 2026-12-16, after the Terms notice reached
the visitor pool and the admin account):

* the rule: an address on an internal domain (the visitor pool's
  ``visitor.scitex.local``, the reserved QA domain ``qa.scitex.invalid``, any
  extra configured domain) or a staff / superuser account is internal;
  everything else -- example.com included -- is a user;
* ``send_user_notice --all-active-users`` skips internal accounts, in the dry
  run and in the real send;
* the status page's user counts leave internal accounts out;
* ``deliver()`` never hands mail for an internal domain to the backend;
* ``deactivate_qa_accounts`` deactivates active QA-domain accounts and never
  touches an account on another domain, whatever username it is given.

Real database, Django's locmem mail backend, no mocks.
"""

from __future__ import annotations

import json
from io import StringIO

import pytest
from django.contrib.auth.models import User
from django.contrib.sessions.backends.db import SessionStore
from django.core import mail
from django.core.management import call_command

from apps.infra.auth_app import internal_accounts as ia
from apps.infra.auth_app.mail_delivery import SUPPRESSED_INTERNAL, deliver
from apps.infra.auth_app.models import MailDeliveryAttempt
from apps.infra.auth_app.user_notices import send as notice_send
from apps.infra.auth_app.user_notices.registry import NOTICES

pytestmark = pytest.mark.django_db

NOTICE = next(iter(NOTICES))
LOCMEM = "django.core.mail.backends.locmem.EmailBackend"
REAL_USER = "alice"
INTERNAL_NAMES = (
    "visitor-001",
    "readonly-visitor",
    "relqa-1",
    "scitex-admin",
    "root-only",
)


@pytest.fixture(autouse=True)
def _locmem(settings):
    settings.EMAIL_BACKEND = LOCMEM
    settings.SITE_URL = "https://hub.example.com"


def _user(name: str, email: str, **extra) -> User:
    return User.objects.create_user(username=name, email=email, **extra)


@pytest.fixture
def population():
    """One account of every kind, all active."""
    return {
        REAL_USER: _user(REAL_USER, "alice@example.com"),
        "visitor-001": _user("visitor-001", "visitor-001@visitor.scitex.local"),
        "readonly-visitor": _user("readonly-visitor", "Readonly@Visitor.Scitex.Local"),
        "relqa-1": _user("relqa-1", ia.qa_email("relqa-1")),
        "scitex-admin": _user("scitex-admin", "admin@example.org", is_staff=True),
        "root-only": _user("root-only", "root@example.org", is_superuser=True),
    }


def _active(name: str) -> bool:
    return User.objects.get(username=name).is_active


# --------------------------------------------------------------------------- #
# The rule
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "address, internal",
    [
        ("visitor-003@visitor.scitex.local", True),
        ("x@VISITOR.SCITEX.LOCAL", True),
        ("rel11qa@qa.scitex.invalid", True),
        ("alice@example.com", False),
        ("someone@scitex.ai", False),
        ("x@visitor.scitex.local.example.com", False),
        ("x@sub.qa.scitex.invalid", False),
        ("", False),
        (None, False),
    ],
)
def test_internal_email_is_decided_by_the_exact_domain(address, internal) -> None:
    # Arrange
    expected = internal
    # Act
    actual = ia.is_internal_email(address)
    # Assert
    assert actual is expected


@pytest.mark.parametrize("name", ["scitex-admin", "root-only"])
def test_staff_and_superusers_are_internal(population, name) -> None:
    # Arrange
    user = population[name]
    # Act
    internal = ia.is_internal_account(user)
    # Assert
    assert internal


def test_a_researcher_is_not_internal(population) -> None:
    # Arrange
    user = population[REAL_USER]
    # Act
    internal = ia.is_internal_account(user)
    # Assert
    assert not internal


def test_the_query_selects_exactly_the_internal_accounts(population) -> None:
    # Arrange
    users = User.objects.all()
    # Act
    selected = set(
        users.filter(ia.internal_accounts_q()).values_list("username", flat=True)
    )
    # Assert
    assert selected == set(INTERNAL_NAMES)


def test_a_configured_extra_domain_is_internal(settings) -> None:
    # Arrange
    settings.SCITEX_HUB_INTERNAL_EMAIL_DOMAINS = ["@Lab.Internal.Example"]
    # Act
    internal = ia.is_internal_email("x@lab.internal.example")
    # Assert
    assert internal


def test_built_in_domains_stay_internal_with_extra_ones(settings) -> None:
    # Arrange
    settings.SCITEX_HUB_INTERNAL_EMAIL_DOMAINS = ["lab.internal.example"]
    # Act
    internal = ia.is_internal_email("x@qa.scitex.invalid")
    # Assert
    assert internal


def test_qa_email_uses_the_reserved_domain() -> None:
    # Arrange
    name = "rel11qa-abc"
    # Act
    address = ia.qa_email(name)
    # Assert
    assert address == "rel11qa-abc@qa.scitex.invalid"


def test_the_qa_domain_is_rfc_reserved_non_deliverable() -> None:
    # Arrange
    reserved_tld = ".invalid"
    # Act
    domain = ia.QA_EMAIL_DOMAIN
    # Assert
    assert domain.endswith(reserved_tld)


@pytest.mark.parametrize("bad", ["", "a@b.c"])
def test_qa_email_refuses_a_non_username(bad) -> None:
    # Arrange
    name = bad
    # Act
    call = lambda: ia.qa_email(name)  # noqa: E731
    # Assert
    with pytest.raises(ValueError):
        call()


# --------------------------------------------------------------------------- #
# Broadcast
# --------------------------------------------------------------------------- #
def test_broadcast_recipients_are_only_real_users(population) -> None:
    # Arrange
    expected = ["alice@example.com"]
    # Act
    addresses = [address for address, _ in notice_send.recipients()]
    # Assert
    assert addresses == expected


def test_broadcast_dry_run_counts_only_real_users(population) -> None:
    # Arrange
    out = StringIO()
    # Act
    call_command("send_user_notice", NOTICE, "--all-active-users", stdout=out)
    # Assert
    assert f"{NOTICE}: 1 recipient(s)" in out.getvalue()


def test_broadcast_send_mails_no_internal_account(population) -> None:
    # Arrange
    args = (NOTICE, "--all-active-users", "--send", "--confirm", NOTICE)
    # Act
    call_command(
        "send_user_notice", *args, "--throttle-seconds", "0", stdout=StringIO()
    )
    # Assert
    assert [m.to for m in mail.outbox] == [["alice@example.com"]]


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #
def test_logged_in_count_leaves_internal_accounts_out(population) -> None:
    # Arrange
    ids = [user.pk for user in population.values()]
    # Act
    count = ia.count_real_user_ids(ids)
    # Assert
    assert count == 1


def test_logged_in_count_of_nobody_is_zero() -> None:
    # Arrange
    ids: list = []
    # Act
    count = ia.count_real_user_ids(ids)
    # Assert
    assert count == 0


def test_session_metric_counts_only_real_users(population) -> None:
    # Arrange
    from apps.infra.public_app.tasks.metrics import _get_active_users_count

    for user in population.values():
        store = SessionStore()
        store["_auth_user_id"] = str(user.pk)
        store.create()
    # Act
    count = _get_active_users_count()
    # Assert
    assert count == 1


def test_status_total_users_leaves_internal_accounts_out(population, rf) -> None:
    # Arrange
    from apps.infra.public_app.views.status.api.realtime import server_status_api

    admin = population["root-only"]
    request = rf.get("/status/api/realtime/")
    request.user = admin
    request.session = SessionStore()
    # Act
    payload = json.loads(server_status_api(request).content)
    # Assert
    assert payload.get("total_users_count") == 1


# --------------------------------------------------------------------------- #
# Mail
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "recipient", ["relqa-1@qa.scitex.invalid", "visitor-001@visitor.scitex.local"]
)
def test_mail_to_an_internal_domain_never_reaches_the_backend(recipient) -> None:
    # Arrange
    calls: list = []
    # Act
    deliver(lambda: calls.append(1) or 1, purpose="notice", recipient=recipient)
    # Assert
    assert calls == []


def test_suppressed_mail_says_why() -> None:
    # Arrange
    recipient = "relqa-1@qa.scitex.invalid"
    # Act
    result = deliver(lambda: 1, purpose="notice", recipient=recipient)
    # Assert
    assert (result.ok, result.reason, result.tries) == (True, SUPPRESSED_INTERNAL, 0)


def test_suppressed_mail_is_not_recorded_as_a_send() -> None:
    # Arrange
    recipient = "relqa-1@qa.scitex.invalid"
    # Act
    deliver(lambda: 1, purpose="notice", recipient=recipient)
    # Assert
    assert not MailDeliveryAttempt.objects.exists()


def test_mail_to_a_real_domain_is_still_sent() -> None:
    # Arrange
    calls: list = []
    # Act
    deliver(lambda: calls.append(1) or 1, purpose="notice", recipient="a@example.com")
    # Assert
    assert calls == [1]


# --------------------------------------------------------------------------- #
# QA account cleanup
# --------------------------------------------------------------------------- #
def test_deactivate_qa_accounts_deactivates_the_qa_account(population) -> None:
    # Arrange
    out = StringIO()
    # Act
    call_command("deactivate_qa_accounts", stdout=out)
    # Assert
    assert not _active("relqa-1")


def test_deactivate_qa_accounts_reports_what_it_did(population) -> None:
    # Arrange
    out = StringIO()
    # Act
    call_command("deactivate_qa_accounts", stdout=out)
    # Assert
    assert "Deactivated 1 QA account(s): relqa-1" in out.getvalue()


@pytest.mark.parametrize(
    "name", [REAL_USER, "visitor-001", "readonly-visitor", "scitex-admin", "root-only"]
)
def test_deactivate_qa_accounts_leaves_every_other_account_active(
    population, name
) -> None:
    # Arrange
    out = StringIO()
    # Act
    call_command("deactivate_qa_accounts", stdout=out)
    # Assert
    assert _active(name)


@pytest.mark.parametrize("name", [REAL_USER, "scitex-admin", "visitor-001"])
def test_deactivate_qa_accounts_ignores_a_named_non_qa_account(
    population, name
) -> None:
    # Arrange
    out = StringIO()
    # Act
    call_command("deactivate_qa_accounts", "--username", name, stdout=out)
    # Assert
    assert _active(name)


def test_deactivate_qa_accounts_by_name_spares_other_qa_accounts(population) -> None:
    # Arrange
    _user("relqa-2", ia.qa_email("relqa-2"))
    # Act
    call_command("deactivate_qa_accounts", "--username", "relqa-2", stdout=StringIO())
    # Assert
    assert (_active("relqa-2"), _active("relqa-1")) == (False, True)


def test_deactivate_qa_accounts_dry_run_changes_nothing(population) -> None:
    # Arrange
    out = StringIO()
    # Act
    call_command("deactivate_qa_accounts", "--dry-run", stdout=out)
    # Assert
    assert _active("relqa-1")


def test_deactivate_qa_accounts_is_idempotent(population) -> None:
    # Arrange
    ia.deactivate_qa_accounts()
    # Act
    second = ia.deactivate_qa_accounts()
    # Assert
    assert second == []


# --------------------------------------------------------------------------- #
# The lifecycle walk uses the QA domain and the cleanup
# --------------------------------------------------------------------------- #
def test_lifecycle_walk_defaults_to_the_qa_domain() -> None:
    # Arrange
    from tests.e2e.lifecycle import conftest as lifecycle

    # Act
    address = lifecycle.DEFAULT_EMAIL_TEMPLATE.format(username="golden-x")
    # Assert
    assert address == ia.qa_email("golden-x")


def test_lifecycle_cleanup_deactivates_qa_accounts() -> None:
    # Arrange
    from tests.e2e.lifecycle import conftest as lifecycle

    # Act
    snippet = lifecycle.CLEANUP_SNIPPET
    # Assert
    assert "deactivate_qa_accounts()" in snippet
