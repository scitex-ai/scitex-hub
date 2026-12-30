#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Monthly grant, credit gate, promotion budget and the SCITEX_API_METER hook.

Real PostgreSQL through pytest-django; no mocks (STX-NM001).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.infra.spend_app.credits import gate, grants, ledger, meter, promotion


def _verified(django_user_model, username):
    from apps.infra.auth_app.models import EmailVerification

    user = django_user_model.objects.create_user(
        username=username, password="x-1", email=f"{username}@example.com"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    return user


@pytest.fixture
def credits_settings(settings):
    settings.CREDITS = {
        "free_monthly_grant_usd": "1.00",
        "promotion_budget_usd": "40",
        "promotion_mode": "shadow",
        "operation_fees_usd": {},
        "purchases_enabled": False,
        "packs": [],
    }
    return settings


@pytest.mark.django_db
def test_a_verified_account_gets_the_monthly_grant_once(
    credits_settings, django_user_model
):
    # Arrange
    user = _verified(django_user_model, "grant-once")
    # Act
    grants.ensure_monthly_grant(user, period="2026-11")
    grants.ensure_monthly_grant(user, period="2026-11")
    # Assert
    assert ledger.balance(user).grant_usd == Decimal("1.00")


@pytest.mark.django_db
def test_an_unverified_account_gets_no_grant(credits_settings, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(
        username="unverified", password="x", email="u@example.com"
    )
    # Act
    entry = grants.ensure_monthly_grant(user, period="2026-11")
    # Assert
    assert (entry, ledger.balance(user).total_usd) == (None, Decimal("0"))


@pytest.mark.django_db
def test_unused_grant_expires_at_the_next_month_and_paid_credit_stays(
    credits_settings, django_user_model
):
    # Arrange
    user = _verified(django_user_model, "grant-roll")
    grants.ensure_monthly_grant(user, period="2026-11")
    ledger.purchase(user, Decimal("3.00"), idempotency_key="p-roll")
    ledger.debit(user, Decimal("0.40"), idempotency_key="d-roll")
    # Act
    grants.ensure_monthly_grant(user, period="2026-12")
    # Assert: 0.60 of November's grant expired; December's 1.00 and the 3.00 paid remain
    assert (ledger.balance(user).grant_usd, ledger.balance(user).paid_usd) == (
        Decimal("1.00"),
        Decimal("3.00"),
    )


@pytest.mark.django_db
def test_the_gate_refuses_an_empty_account_with_a_top_up_link(
    credits_settings, django_user_model
):
    # Arrange
    user = django_user_model.objects.create_user(
        username="empty", password="x", email="e@example.com"
    )
    # Act
    try:
        gate.require_credit(user, token_id="key_x", operation_id="stats.ttest")
        payload = {}
    except gate.InsufficientCredit as exc:
        payload = gate.problem_payload(exc)
    # Assert
    assert (payload["status"], payload["code"], payload["link"]) == (
        402,
        "host.insufficient_credit",
        "/accounts/settings/billing/",
    )


@pytest.mark.django_db
def test_the_gate_admits_a_verified_account_on_its_first_call(
    credits_settings, django_user_model
):
    # Arrange
    user = _verified(django_user_model, "first-call")
    # Act
    balance = gate.require_credit(user, operation_id="stats.ttest")
    # Assert
    assert balance.total_usd == Decimal("1.00")


def _event(user, request_id, **extra):
    return {
        "request_id": request_id,
        "operation_id": "stats.ttest",
        "package": "scitex-stats",
        "status": 200,
        "user_id": user.pk if user else None,
        "token_id": "key_meter",
        "payer": "caller",
        "cpu_seconds": 36,
        "egress_bytes": 0,
        **extra,
    }


@pytest.mark.django_db
def test_a_caller_paid_event_debits_the_catalog_compute_rate(
    credits_settings, django_user_model
):
    # Arrange: 36 CPU-seconds at the catalog's 0.05 USD per CPU-Unit-hour = 0.0005
    user = _verified(django_user_model, "meter-caller")
    grants.ensure_monthly_grant(user)
    # Act
    meter.ApiUsageMeter.record(_event(user, "req-caller"))
    # Assert
    assert ledger.balance(user).total_usd == Decimal("0.9995")


@pytest.mark.django_db
def test_a_free_call_without_an_account_leaves_no_address(credits_settings):
    # Arrange
    address = "203.0.113.7"
    event = _event(None, "req-free", token_id=f"ip:{address}", payer="promotion")
    # Act
    entry = meter.record_event(event)
    # Assert
    stored = " ".join(str(getattr(entry, f.name)) for f in entry._meta.fields)
    assert (address in stored, len(entry.detail["client"])) == (False, 16)


@pytest.mark.django_db
def test_a_call_with_an_account_still_names_its_key(
    credits_settings, django_user_model
):
    # Arrange
    user = _verified(django_user_model, "meter-key")
    grants.ensure_monthly_grant(user)
    # Act
    entry = meter.record_event(_event(user, "req-key"))
    # Assert
    assert (entry.token_id, "client" in entry.detail) == ("key_meter", False)


@pytest.mark.django_db
def test_the_same_event_recorded_twice_debits_once(credits_settings, django_user_model):
    # Arrange
    user = _verified(django_user_model, "meter-twice")
    grants.ensure_monthly_grant(user)
    # Act
    meter.ApiUsageMeter.record(_event(user, "req-twice"))
    meter.ApiUsageMeter.record(_event(user, "req-twice"))
    # Assert
    assert ledger.balance(user).total_usd == Decimal("0.9995")


@pytest.mark.django_db
def test_a_job_finish_event_is_a_second_entry_for_the_same_request(
    credits_settings, django_user_model
):
    # Arrange
    user = _verified(django_user_model, "meter-job")
    grants.ensure_monthly_grant(user)
    meter.ApiUsageMeter.record(_event(user, "req-job"))
    # Act
    meter.ApiUsageMeter.record(_event(user, "req-job", job_id="job-1", cpu_seconds=72))
    # Assert
    assert ledger.balance(user).total_usd == Decimal("0.9985")


@pytest.mark.django_db
def test_a_sponsored_event_is_booked_to_promotion_and_leaves_the_caller_alone(
    credits_settings, django_user_model
):
    # Arrange
    user = _verified(django_user_model, "meter-promo")
    grants.ensure_monthly_grant(user)
    # Act
    meter.ApiUsageMeter.record(
        _event(user, "req-promo", payer="promotion", sponsored=True)
    )
    # Assert
    assert (
        ledger.balance(user).total_usd,
        promotion.promotion_spend_usd("public_compute"),
    ) == (
        Decimal("1.00"),
        Decimal("0.0005"),
    )


@pytest.mark.django_db
def test_the_promotion_budget_reports_exhaustion_at_the_budget(credits_settings):
    # Arrange
    credits_settings.CREDITS = {
        **credits_settings.CREDITS,
        "promotion_budget_usd": "0.001",
    }
    promotion.record_promotion_usage(Decimal("0.001"), idempotency_key="promo-full")
    # Act
    exhausted = promotion.promotion_budget_exhausted("public_compute")
    # Assert
    assert (exhausted, promotion.promotion_enforced()) == (True, False)


@pytest.mark.django_db
def test_a_meter_failure_never_raises_into_the_response(credits_settings):
    # Arrange: an event for a user that does not exist
    event = {"request_id": "req-ghost", "payer": "caller", "user_id": 987654321}
    # Act
    result = meter.ApiUsageMeter.record(event)
    # Assert
    assert result is None


@pytest.mark.django_db
def test_crossing_promotion_thresholds_alerts_ops_once_each(
    credits_settings, mailoutbox
):
    # Arrange: a 1.00 budget, then bookings to 60 % and to 120 %
    credits_settings.CREDITS = {
        **credits_settings.CREDITS,
        "promotion_budget_usd": "1.00",
    }
    credits_settings.ADMINS = [("ops", "ops@example.com")]
    promotion.record_promotion_usage(Decimal("0.60"), idempotency_key="promo-a")
    promotion.record_promotion_usage(Decimal("0.60"), idempotency_key="promo-b")
    # Act: a further booking crosses nothing new
    promotion.record_promotion_usage(Decimal("0.10"), idempotency_key="promo-c")
    # Assert
    assert sorted(
        m.subject.split("% used")[0].rsplit(" ", 1)[-1] for m in mailoutbox
    ) == ["100", "50", "80"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
