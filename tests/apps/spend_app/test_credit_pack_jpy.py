#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""JPY credit packs, refunds, disputes, checkout limits and the paid-API per-call fee.

What runs where (no mocks, STX-NM001):

* Webhook tests cross a real socket into a real Django server and post events
  signed with Stripe's documented v1 scheme (HMAC-SHA256 over
  ``"{t}.{body}"``, https://docs.stripe.com/webhooks#verify-manually). Stripe
  itself is not called: these prove OUR verification, idempotency and ledger.
* Ledger, rate-limit and fee tests use the real PostgreSQL ledger.
* ``test_stripe_test_mode_*`` call the real Stripe API in TEST mode and run only
  when ``SCITEX_HUB_STRIPE_SECRET_KEY`` holds a test key (``sk_test_``/``rk_test_``);
  otherwise they are skipped with that reason. They never complete a payment:
  paying on Stripe's hosted page needs a browser and is a manual step of the
  runbook (Stripe test card 4242 4242 4242 4242).
"""

from __future__ import annotations

import os
import re
import time
from decimal import Decimal

import pytest
import requests

from ._credits_http import SignedInHttp, real_http_server, signed_webhook  # noqa: F401

WEBHOOK_SECRET = "whsec_jpy_pack_tests"  # pragma: allowlist secret
FAKE_TEST_KEY = "sk_test_not-a-real-key-for-jpy-tests"  # pragma: allowlist secret
PACK = {"id": "pack-jpy-1000", "credit_usd": "6.00", "price_jpy": 1_000}


@pytest.fixture
def jpy_credits(settings):
    settings.STRIPE_SECRET_KEY = FAKE_TEST_KEY
    settings.STRIPE_WEBHOOK_SECRET = WEBHOOK_SECRET
    settings.SUBSCRIPTIONS_ENABLED = False
    settings.CREDITS = {
        "free_monthly_grant_usd": "1.00",
        "promotion_budget_usd": "40",
        "promotion_mode": "shadow",
        "operation_fees_usd": {"writer.compiles.create": "0.10"},
        "purchases_enabled": True,
        "packs": [PACK],
        "checkout_limits": {"per_user_hour": 3, "per_user_day": 5, "per_ip_hour": 4},
    }
    return settings


def _verified(django_user_model, username):
    from apps.infra.auth_app.models import EmailVerification

    user = django_user_model.objects.create_user(
        username=username, password="x-jpy-1", email=f"{username}@example.com"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    return user


def _paid_session_event(user, event_id, *, amount_total=1_000, currency="jpy"):
    return {
        "id": event_id,
        "type": "checkout.session.completed",
        "livemode": False,
        "data": {
            "object": {
                "id": f"cs_test_{user.pk}_jpy",
                "object": "checkout.session",
                "mode": "payment",
                "payment_status": "paid",
                "status": "complete",
                "amount_total": amount_total,
                "currency": currency,
                "client_reference_id": str(user.pk),
                "payment_intent": f"pi_test_{user.pk}_jpy",
                "invoice": None,
                "livemode": False,
                "metadata": {
                    "kind": "credit_pack",
                    "user_pk": str(user.pk),
                    "pack_id": PACK["id"],
                    "credit_usd": PACK["credit_usd"],
                    "currency": "jpy",
                    "unit_amount": "1000",
                },
            }
        },
    }


def _refund_event(user, event_id, *, refunded):
    return {
        "id": event_id,
        "type": "charge.refunded",
        "livemode": False,
        "data": {
            "object": {
                "id": f"ch_test_{user.pk}_jpy",
                "object": "charge",
                "amount": 1_000,
                "amount_refunded": refunded,
                "currency": "jpy",
                "payment_intent": f"pi_test_{user.pk}_jpy",
                "refunded": refunded >= 1_000,
                "livemode": False,
            }
        },
    }


def _dispute_event(user, event_id, event_type, *, status="needs_response"):
    return {
        "id": event_id,
        "type": event_type,
        "livemode": False,
        "data": {
            "object": {
                "id": f"dp_test_{user.pk}",
                "object": "dispute",
                "charge": f"ch_test_{user.pk}_jpy",
                "payment_intent": f"pi_test_{user.pk}_jpy",
                "amount": 1_000,
                "currency": "jpy",
                "reason": "fraudulent",
                "status": status,
            }
        },
    }


def _deliver(server, event):
    body, headers = signed_webhook(event, WEBHOOK_SECRET)
    return requests.post(
        server.url + "/billing/webhook/stripe/", data=body, headers=headers, timeout=60
    )


# ------------------------------------------------------- USD-priced packs


@pytest.mark.django_db(transaction=True)
def test_usd_packs_show_the_dollar_price_and_the_card_issuer_conversion_note(
    real_http_server, jpy_credits, django_user_model
):
    # Arrange: the operator's choice (uid 431): packs charged in USD
    jpy_credits.CREDITS = {
        **jpy_credits.CREDITS,
        "packs": [{"id": "pack-3usd", "credit_usd": "3.00", "price_usd": "3.00"}],
    }
    http = SignedInHttp(real_http_server.url, _verified(django_user_model, "usd-page"))
    # Act
    html = http.get("/accounts/settings/billing/").text
    # Assert
    assert (
        "pay $3.00 (tax included)" in html,
        'data-billing-currency-note="usd"' in html,
    ) == (True, True)


# ---------------------------------------------------------------- webhooks


@pytest.mark.django_db(transaction=True)
def test_a_paid_jpy_pack_adds_its_credit_once(
    real_http_server, jpy_credits, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "jpy-once")
    event = _paid_session_event(user, "evt_jpy_once")
    # Act
    first = _deliver(real_http_server, event)
    second = _deliver(real_http_server, event)
    # Assert
    assert (first.status_code, second.status_code, ledger.balance(user).paid_usd) == (
        200,
        200,
        Decimal("6.000000"),
    )


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="a session paid in another currency with the same number was credited"
)
def test_a_pack_paid_in_the_wrong_currency_is_not_credited(
    real_http_server, jpy_credits, django_user_model
):
    # Arrange: 1000 USD cents is not 1000 yen
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "jpy-usd")
    # Act
    _deliver(real_http_server, _paid_session_event(user, "evt_jpy_usd", currency="usd"))
    # Assert
    assert ledger.balance(user).paid_usd == 0


@pytest.mark.django_db(transaction=True)
def test_a_full_refund_removes_the_credit_once_and_keeps_the_chain_valid(
    real_http_server, jpy_credits, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "jpy-refund")
    _deliver(real_http_server, _paid_session_event(user, "evt_jpy_refund_paid"))
    refund = _refund_event(user, "evt_jpy_refund", refunded=1_000)
    # Act
    _deliver(real_http_server, refund)
    _deliver(real_http_server, refund)
    # Assert
    assert (
        ledger.balance(user).paid_usd,
        ledger.verify_account(ledger.account_for(user)),
    ) == (Decimal("0"), [])


@pytest.mark.django_db(transaction=True)
def test_a_partial_then_full_refund_removes_the_credit_proportionally(
    real_http_server, jpy_credits, django_user_model
):
    # Arrange: amount_refunded is cumulative on the charge
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "jpy-partial")
    _deliver(real_http_server, _paid_session_event(user, "evt_jpy_partial_paid"))
    # Act
    _deliver(real_http_server, _refund_event(user, "evt_jpy_p1", refunded=250))
    after_quarter = ledger.balance(user).paid_usd
    _deliver(real_http_server, _refund_event(user, "evt_jpy_p2", refunded=1_000))
    # Assert
    assert (after_quarter, ledger.balance(user).paid_usd) == (
        Decimal("4.500000"),
        Decimal("0"),
    )


@pytest.mark.django_db(transaction=True)
def test_a_refund_after_the_credit_was_spent_records_a_shortfall_not_a_negative(
    real_http_server, jpy_credits, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credit_models import CreditEntry
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "jpy-spent")
    _deliver(real_http_server, _paid_session_event(user, "evt_jpy_spent_paid"))
    ledger.debit(user, "5.00", idempotency_key="spend-before-refund")
    # Act
    _deliver(
        real_http_server, _refund_event(user, "evt_jpy_spent_refund", refunded=1_000)
    )
    # Assert
    adjustment = CreditEntry.objects.get(
        account__user=user, kind=CreditEntry.Kind.ADJUSTMENT
    )
    assert (ledger.balance(user).paid_usd, adjustment.detail["shortfall_usd"]) == (
        Decimal("0"),
        "5.000000",
    )


@pytest.mark.django_db(transaction=True)
def test_an_opened_dispute_holds_the_credit_once(
    real_http_server, jpy_credits, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "jpy-dispute")
    _deliver(real_http_server, _paid_session_event(user, "evt_jpy_dispute_paid"))
    opened = _dispute_event(user, "evt_jpy_dispute_open", "charge.dispute.created")
    # Act
    first = _deliver(real_http_server, opened)
    _deliver(real_http_server, opened)
    # Assert
    assert (first.status_code, ledger.balance(user).paid_usd) == (200, Decimal("0"))


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("status", "expected"),
    [("won", Decimal("6.000000")), ("lost", Decimal("0"))],
    ids=["won-releases", "lost-keeps-held"],
)
def test_a_closed_dispute_releases_the_hold_only_if_won(
    real_http_server, jpy_credits, django_user_model, status, expected
):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, f"jpy-dispute-{status}")
    _deliver(real_http_server, _paid_session_event(user, f"evt_jpy_dp_paid_{status}"))
    _deliver(
        real_http_server,
        _dispute_event(user, f"evt_jpy_dp_open_{status}", "charge.dispute.created"),
    )
    closed = _dispute_event(
        user, f"evt_jpy_dp_close_{status}", "charge.dispute.closed", status=status
    )
    # Act
    _deliver(real_http_server, closed)
    _deliver(real_http_server, closed)
    # Assert
    assert (
        ledger.balance(user).paid_usd,
        ledger.verify_account(ledger.account_for(user)),
    ) == (expected, [])


@pytest.mark.django_db(transaction=True)
def test_a_refund_after_a_dispute_hold_takes_back_nothing_twice(
    real_http_server, jpy_credits, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credit_models import CreditEntry
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "jpy-dispute-refund")
    _deliver(real_http_server, _paid_session_event(user, "evt_jpy_dr_paid"))
    _deliver(
        real_http_server,
        _dispute_event(user, "evt_jpy_dr_open", "charge.dispute.created"),
    )
    # Act
    _deliver(real_http_server, _refund_event(user, "evt_jpy_dr_refund", refunded=1_000))
    # Assert
    assert (
        CreditEntry.objects.filter(
            account__user=user, kind=CreditEntry.Kind.ADJUSTMENT
        ).count(),
        ledger.balance(user).paid_usd,
    ) == (1, Decimal("0"))


# ------------------------------------------------- checkout construction


@pytest.mark.django_db
def test_the_checkout_session_is_one_card_payment_in_yen_with_3ds(
    jpy_credits, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import config, purchase

    user = _verified(django_user_model, "jpy-params")
    # Act
    params = purchase.session_parameters(
        user, config.pack(PACK["id"]), success_url="https://s/", cancel_url="https://c/"
    )
    price = params["line_items"][0]["price_data"]
    # Assert
    assert (
        params["mode"],
        params["allowed_payment_method_types"],
        params["payment_method_options"]["card"]["request_three_d_secure"],
        price["currency"],
        price["unit_amount"],
        params["payment_intent_data"]["metadata"]["unit_amount"],
        params["expires_at"] - int(time.time()) >= 29 * 60,
    ) == ("payment", ["card"], "any", "jpy", 1_000, "1000", True)


def _raised(fn, *args, **kwargs) -> str:
    """``"<ExceptionName>: <message>"`` of what ``fn`` raised, or ``""``."""
    try:
        fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - the test inspects what was raised
        return f"{type(exc).__name__}: {exc}"
    return ""


def test_a_pack_below_stripes_minimum_charge_is_refused(settings):
    # Arrange: Stripe's JPY minimum is 50 yen
    from apps.infra.spend_app.credits import config

    settings.CREDITS = {"packs": [{"id": "tiny", "credit_usd": "0.1", "price_jpy": 49}]}
    # Act
    error = _raised(config.packs)
    # Assert
    assert error.startswith("ValueError") and "minimum charge" in error


@pytest.mark.django_db
def test_an_unverified_account_is_refused_before_stripe_is_called(
    jpy_credits, django_user_model
):
    # Arrange: stripe_client=None would raise AttributeError if it were reached
    from apps.infra.spend_app.credits import purchase

    user = django_user_model.objects.create_user(
        username="jpy-unverified", password="x", email="u@example.com"
    )
    # Act
    error = _raised(
        purchase.start_checkout,
        user,
        PACK["id"],
        stripe_client=None,
        success_url="s",
        cancel_url="c",
    )
    # Assert
    assert (
        error == "PurchaseUnavailable: Verify your email address before buying credit."
    )


@pytest.mark.django_db
def test_opening_too_many_payment_pages_is_refused_per_account_only(
    jpy_credits, django_user_model
):
    # Arrange: the per-account cap in jpy_credits is 3 per hour
    from django.core.cache import cache

    from apps.infra.spend_app.credits import purchase

    cache.clear()
    user = _verified(django_user_model, "jpy-rate")
    other = _verified(django_user_model, "jpy-rate-other")
    for _ in range(3):
        purchase.check_checkout_rate(user)
    # Act
    fourth = _raised(purchase.check_checkout_rate, user)
    others_first = _raised(purchase.check_checkout_rate, other)
    # Assert
    assert (fourth.split(":")[0], others_first) == ("CheckoutRateLimited", "")


@pytest.mark.django_db
def test_opening_too_many_payment_pages_is_refused_per_ip_across_accounts(
    jpy_credits, django_user_model
):
    # Arrange: the per-IP cap in jpy_credits is 4 per hour
    from django.core.cache import cache

    from apps.infra.spend_app.credits import purchase

    cache.clear()
    users = [_verified(django_user_model, f"jpy-ip-{i}") for i in range(5)]
    for user in users[:4]:
        purchase.check_checkout_rate(user, "203.0.113.7")
    # Act
    error = _raised(purchase.check_checkout_rate, users[4], "203.0.113.7")
    # Assert
    assert error.startswith("CheckoutRateLimited")


# ------------------------------------------------------ paid-API per-call fee


def _compile_event(user, request_id, **extra):
    return {
        "request_id": request_id,
        "operation_id": "writer.compiles.create",
        "user_id": user.pk,
        "token_id": "tok12345",
        "payer": "caller",
        "status": 202,
        "cpu_seconds": 0,
        "egress_bytes": 0,
        **extra,
    }


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("extra", "expected_total"),
    [
        ({}, Decimal("0.900000")),  # accepted compile: the 0.10 fee
        ({"status": 422}, Decimal("1.000000")),  # refused: free
        ({"status": 503}, Decimal("1.000000")),  # failed: free
        ({"job_id": "job-1"}, Decimal("1.000000")),  # job-finished event: no 2nd fee
    ],
    ids=["accepted", "refused", "failed", "job-event"],
)
def test_the_paid_api_fee_is_charged_once_and_only_for_a_successful_call(
    jpy_credits, django_user_model, extra, expected_total
):
    # Arrange
    from apps.infra.spend_app.credits import grants, ledger, meter

    user = _verified(
        django_user_model, f"fee-{'-'.join(map(str, extra.values())) or 'ok'}"
    )
    grants.ensure_monthly_grant(user)
    # Act
    meter.ApiUsageMeter.record(_compile_event(user, "req-fee", **extra))
    # Assert
    assert ledger.balance(user).total_usd == expected_total


@pytest.mark.django_db
def test_a_sponsored_call_never_charges_the_fee_to_the_promotion_budget(jpy_credits):
    # Arrange
    from apps.infra.spend_app.credits import rates

    event = {
        "operation_id": "writer.compiles.create",
        "status": 202,
        "payer": "promotion",
    }
    # Act
    usd, breakdown = rates.price_event(event)
    # Assert
    assert (usd, breakdown["operation_fee_usd"]) == (Decimal("0.000000"), "0")


# ------------------------------------------------ Stripe TEST mode (real API)


def _stripe_test_key() -> str:
    key = os.environ.get("SCITEX_HUB_STRIPE_SECRET_KEY", "")
    return key if key.startswith(("sk_test_", "rk_test_")) else ""


needs_stripe_test_key = pytest.mark.skipif(
    not _stripe_test_key(),
    reason=(
        "SCITEX_HUB_STRIPE_SECRET_KEY is not a Stripe TEST key: the real "
        "test-mode Checkout calls are skipped (live keys are never used by tests)"
    ),
)


@needs_stripe_test_key
@pytest.mark.django_db
def test_stripe_test_mode_opens_a_yen_card_checkout_and_an_unpaid_return_credits_nothing(
    jpy_credits, django_user_model
):
    # Arrange: the real Stripe API in test mode; no money can move with a test key
    stripe = pytest.importorskip("stripe", reason="the stripe SDK is not installed")

    from apps.infra.spend_app.credits import ledger, purchase

    jpy_credits.STRIPE_SECRET_KEY = _stripe_test_key()
    stripe.api_key = _stripe_test_key()
    user = _verified(django_user_model, f"jpy-stripe-{int(time.time())}")
    url = purchase.start_checkout(
        user,
        PACK["id"],
        stripe_client=stripe,
        success_url="https://example.com/ok?session_id={CHECKOUT_SESSION_ID}",
        cancel_url="https://example.com/cancel",
    )
    # The hosted URL carries the session id: .../c/pay/cs_test_...#...
    session_id = re.search(r"(cs_test_[A-Za-z0-9]+)", url or "").group(1)
    session = stripe.checkout.Session.retrieve(session_id)
    try:
        # Act
        entry = purchase.complete_from_return(user, session.id, stripe_client=stripe)
        # Assert
        assert (
            session.livemode,
            session.currency,
            session.amount_total,
            list(
                getattr(session, "allowed_payment_method_types", None)
                or session.payment_method_types
            ),
            session.payment_status,
            session.metadata["unit_amount"],
            entry,
            ledger.balance(user).paid_usd,
        ) == (False, "jpy", 1_000, ["card"], "unpaid", "1000", None, Decimal("0"))
    finally:
        stripe.checkout.Session.expire(session.id)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
