#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The prepaid-credit ledger: balances, idempotency, append-only, hash chain.

Real PostgreSQL through pytest-django; no mocks (STX-NM001).
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction

from apps.infra.spend_app.credit_models import CreditAccount, CreditEntry
from apps.infra.spend_app.credits import ledger


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(
        username="ledger-user", password="x-1", email="l@example.com"
    )


@pytest.mark.django_db
def test_grant_then_debit_leaves_the_difference(user):
    # Arrange
    ledger.grant(user, Decimal("1.00"), idempotency_key="g1")
    # Act
    ledger.debit(user, Decimal("0.25"), idempotency_key="d1")
    # Assert
    assert ledger.balance(user).total_usd == Decimal("0.75")


@pytest.mark.django_db
def test_debit_draws_the_grant_before_paid_credit(user):
    # Arrange
    ledger.grant(user, Decimal("1.00"), idempotency_key="g2")
    ledger.purchase(user, Decimal("5.00"), idempotency_key="p2")
    # Act
    ledger.debit(user, Decimal("1.50"), idempotency_key="d2")
    # Assert
    assert (ledger.balance(user).grant_usd, ledger.balance(user).paid_usd) == (
        Decimal("0"),
        Decimal("4.5"),
    )


@pytest.mark.django_db
def test_a_debit_larger_than_the_balance_stops_at_zero_and_records_the_shortfall(user):
    # Arrange
    ledger.grant(user, Decimal("0.10"), idempotency_key="g3")
    # Act
    result = ledger.debit(user, Decimal("0.30"), idempotency_key="d3")
    # Assert
    assert (
        ledger.balance(user).total_usd,
        result.shortfall_usd,
        result.entry.rated_usd,
    ) == (
        Decimal("0"),
        Decimal("0.20"),
        Decimal("0.300000"),
    )


@pytest.mark.django_db
def test_a_replayed_debit_is_applied_once(user):
    # Arrange
    ledger.grant(user, Decimal("1.00"), idempotency_key="g4")
    ledger.debit(user, Decimal("0.40"), idempotency_key="api:req-1:call")
    # Act
    replay = ledger.debit(user, Decimal("0.40"), idempotency_key="api:req-1:call")
    # Assert
    assert (replay.created, ledger.balance(user).total_usd) == (False, Decimal("0.6"))


@pytest.mark.django_db
def test_the_database_refuses_a_negative_balance_even_if_code_tried(user):
    # Arrange
    account = ledger.account_for(user)
    # Act
    try:
        with transaction.atomic():
            CreditAccount.objects.filter(pk=account.pk).update(
                paid_balance_usd=Decimal("-1")
            )
        outcome = "accepted"
    except IntegrityError:
        outcome = "refused"
    # Assert
    assert outcome == "refused"


@pytest.mark.django_db
def test_entries_cannot_be_edited_through_the_model(user):
    # Arrange
    entry, _ = ledger.grant(user, Decimal("1.00"), idempotency_key="g5")
    entry.detail = {"tampered": True}
    # Act
    try:
        entry.save()
        outcome = "saved"
    except ValueError as exc:
        outcome = str(exc)
    # Assert
    assert outcome == "CreditEntry is append-only"


@pytest.mark.django_db
def test_an_intact_account_verifies_clean(user):
    # Arrange
    ledger.grant(user, Decimal("1.00"), idempotency_key="g6")
    ledger.purchase(user, Decimal("2.00"), idempotency_key="p6")
    ledger.debit(user, Decimal("0.123456"), idempotency_key="d6", token_id="sk_abc")
    # Act
    problems = ledger.verify_account(ledger.account_for(user))
    # Assert
    assert problems == []


@pytest.mark.django_db
def test_an_entry_changed_behind_the_ledger_is_detected(user):
    # Arrange: an edit made with raw SQL, bypassing the model's guard
    ledger.grant(user, Decimal("1.00"), idempotency_key="g7")
    entry, _ = ledger.debit(user, Decimal("0.10"), idempotency_key="d7").entry, None
    with connection.cursor() as cursor:
        cursor.execute(
            f"UPDATE {CreditEntry._meta.db_table} SET rated_usd = 0 WHERE id = %s",
            [entry.pk],
        )
    # Act
    problems = ledger.verify_account(ledger.account_for(user))
    # Assert
    assert any("row_hash" in p for p in problems)


@pytest.mark.django_db
def test_usage_is_reported_per_api_key(user):
    # Arrange
    ledger.grant(user, Decimal("1.00"), idempotency_key="g8")
    ledger.debit(user, Decimal("0.10"), idempotency_key="d8a", token_id="key_a")
    ledger.debit(user, Decimal("0.20"), idempotency_key="d8b", token_id="key_a")
    ledger.debit(user, Decimal("0.05"), idempotency_key="d8c", token_id="key_b")
    # Act
    rows = {
        row["token_id"]: (row["calls"], row["rated_usd"])
        for row in ledger.usage_by_key(user)
    }
    # Assert
    assert rows == {
        "key_a": (2, Decimal("0.300000")),
        "key_b": (1, Decimal("0.050000")),
    }


@pytest.mark.django_db
def test_paid_credit_marks_the_paid_tier_and_grant_credit_does_not(user):
    # Arrange
    ledger.grant(user, Decimal("1.00"), idempotency_key="g9")
    before = ledger.has_paid_credit(user)
    ledger.purchase(user, Decimal("5.00"), idempotency_key="p9")
    # Act
    after = ledger.has_paid_credit(user)
    # Assert
    assert (before, after) == (False, True)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
