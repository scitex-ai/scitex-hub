"""Unused purchased credit at a reference date, rebuilt from the ledger.

Real users and ledger rows written through the ledger API (grant, purchase,
debit) in the PostgreSQL test database, and the real management command.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from apps.infra.spend_app.credit_models import CreditEntry
from apps.infra.spend_app.credits import ledger, unused_balance


def _today_jst() -> date:
    return datetime.now(unused_balance.JST).date()


@pytest.fixture
def books(django_user_model):
    alice = django_user_model.objects.create_user(username="unused-alice")
    bob = django_user_model.objects.create_user(username="unused-bob")
    ledger.grant(alice, Decimal("1.00"), idempotency_key="u-grant-a")
    ledger.purchase(alice, Decimal("10.00"), idempotency_key="u-buy-a")
    # 1.00 from the grant, 2.00 from purchased credit.
    ledger.debit(alice, Decimal("3.00"), idempotency_key="u-debit-a")
    ledger.purchase(bob, Decimal("3.00"), idempotency_key="u-buy-b")
    return alice, bob


@pytest.mark.django_db
def test_only_unused_purchased_credit_counts(books):
    # Arrange: alice 10 - 2 purchased left, bob 3; the grant is not counted
    reference = _today_jst()
    # Act
    report = unused_balance.unused_paid_balance(reference)
    # Assert
    assert (
        report.unused_paid_usd,
        report.unused_paid_from_deltas_usd,
        report.accounts_with_balance,
        report.consistent,
    ) == (Decimal("11.000000"), Decimal("11.000000"), 2, True)


@pytest.mark.django_db
def test_rows_after_the_end_of_the_reference_day_are_not_counted(books):
    # Arrange: the rows were written today, after yesterday's 24:00 JST
    reference = _today_jst() - timedelta(days=1)
    # Act
    report = unused_balance.unused_paid_balance(reference)
    # Assert
    assert (report.unused_paid_usd, report.accounts_with_balance) == (Decimal("0"), 0)


@pytest.mark.django_db
def test_a_tampered_row_is_reported(books):
    # Arrange: rewrite an amount behind the ledger's back
    entry = CreditEntry.objects.get(idempotency_key="u-buy-b")
    CreditEntry.objects.filter(pk=entry.pk).update(paid_delta_usd=Decimal("30"))
    # Act
    report = unused_balance.unused_paid_balance(_today_jst())
    # Assert
    assert (
        report.consistent,
        any("row_hash" in p for p in report.problems),
        report.unused_paid_from_deltas_usd,
    ) == (False, True, Decimal("38.000000"))


def test_the_cutoff_is_the_end_of_the_day_in_japan():
    # Arrange
    reference = date(2027, 3, 31)
    # Act
    cutoff = unused_balance.cutoff_for(reference)
    # Assert
    assert cutoff.isoformat() == "2027-04-01T00:00:00+09:00"


def test_reference_dates_are_march_31_and_september_30():
    # Arrange
    start, end = date(2026, 4, 1), date(2027, 10, 1)
    # Act
    dates = unused_balance.reference_dates(start, end)
    # Assert
    assert dates == [date(2026, 9, 30), date(2027, 3, 31), date(2027, 9, 30)]


def test_the_latest_passed_reference_date():
    # Arrange
    today = date(2027, 4, 1)
    # Act
    latest = unused_balance.latest_passed_reference_date(today)
    # Assert
    assert latest == date(2027, 3, 31)


@pytest.mark.django_db
def test_the_command_prints_the_figure_as_json(books):
    # Arrange
    out = StringIO()
    # Act
    call_command(
        "credit_unused_paid_balance",
        "--date",
        _today_jst().isoformat(),
        "--json",
        stdout=out,
    )
    rows = json.loads(out.getvalue())
    # Assert
    assert [(r["unused_paid_usd"], r["consistent"]) for r in rows] == [
        ("11.000000", True)
    ]


@pytest.mark.django_db
def test_the_command_fails_on_a_tampered_ledger(books):
    # Arrange
    entry = CreditEntry.objects.get(idempotency_key="u-buy-a")
    CreditEntry.objects.filter(pk=entry.pk).update(paid_delta_usd=Decimal("99"))
    message = ""
    # Act
    try:
        call_command(
            "credit_unused_paid_balance",
            "--date",
            _today_jst().isoformat(),
            stdout=StringIO(),
        )
    except CommandError as exc:
        message = str(exc)
    # Assert
    assert "failed its check" in message
