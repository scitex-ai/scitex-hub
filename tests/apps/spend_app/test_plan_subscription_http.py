#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Monthly plans (Academic / General) over real HTTP: upgrade control, webhook lifecycle.

Every request crosses a real socket into a real Django server through
sessions, CSRF and middleware, against the real database. Nothing is mocked
(STX-NM001): webhook events are signed locally with the configured signing
secret, exactly as Stripe signs a delivery, and their bodies have the shape
Stripe sends (API 2026-11-18: an invoice names its subscription under
``parent.subscription_details``). The Checkout Session itself is created by
Stripe's own TEST mode on the dev hub (tests/e2e/lifecycle U06).

Amounts are never written here: they are read from the pricing SSOT
(pricing.json through ``catalog.plan_terms``), as the product reads them.
"""

from __future__ import annotations

import time
from decimal import Decimal

import pytest
import requests

from ._credits_http import SignedInHttp, real_http_server, signed_webhook  # noqa: F401

BILLING = "/accounts/settings/billing/"
WEBHOOK = "/billing/webhook/stripe/"
FAKE_TEST_KEY = "sk_test_not-a-real-key-for-http-tests"
FAKE_LIVE_KEY = "sk_live_not-a-real-key-for-http-tests"
WEBHOOK_SECRET = "whsec_http_tests_only"  # pragma: allowlist secret
ACADEMIC = "subscription-student"
GENERAL = "subscription-general"
PRICE_IDS = {ACADEMIC: "price_test_academic", GENERAL: "price_test_general"}


@pytest.fixture
def plans_on(settings):
    settings.STRIPE_SECRET_KEY = FAKE_TEST_KEY
    settings.STRIPE_WEBHOOK_SECRET = WEBHOOK_SECRET
    settings.SUBSCRIPTIONS_ENABLED = True
    settings.STRIPE_PRICE_IDS = dict(PRICE_IDS)
    settings.CREDITS = {
        **settings.CREDITS,
        "free_monthly_grant_usd": "1.00",
        "purchases_enabled": True,
    }
    return settings


def _terms(pricing_id):
    from apps.infra.spend_app.services import catalog

    return catalog.plan_terms(pricing_id)


def _verified(django_user_model, username):
    from apps.infra.auth_app.models import EmailVerification
    from apps.infra.auth_app.onboarding import begin_social_signup, mark_activated

    user = django_user_model.objects.create_user(
        username=username, password="x-http-1", email=f"{username}@example.com"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    begin_social_signup(user, "email")
    mark_activated(user, pricing_id="subscription-free")
    return user


def _deliver(server, event):
    body, headers = signed_webhook(event, WEBHOOK_SECRET)
    return requests.post(server.url + WEBHOOK, data=body, headers=headers, timeout=60)


def _subscription(
    user, event_id, kind, *, status="trialing", cancel=False, sub="sub_test_1"
):
    now = int(time.time())
    return {
        "id": event_id,
        "type": f"customer.subscription.{kind}",
        "livemode": False,
        "data": {
            "object": {
                "id": sub,
                "object": "subscription",
                "customer": "cus_test_1",
                "status": status,
                "cancel_at_period_end": cancel,
                "trial_start": now,
                "trial_end": now + 30 * 86_400,
                "livemode": False,
                "metadata": {"user_pk": str(user.pk), "pricing_id": ACADEMIC},
                "items": {
                    "data": [
                        {
                            "current_period_end": now + 30 * 86_400,
                            "price": {"id": PRICE_IDS[ACADEMIC]},
                        }
                    ]
                },
            }
        },
    }


def _invoice(
    user,
    event_id,
    invoice_id,
    *,
    reason="subscription_create",
    kind="invoice.paid",
    sub="sub_test_1",
    paid=0,
):
    return {
        "id": event_id,
        "type": kind,
        "livemode": False,
        "data": {
            "object": {
                "id": invoice_id,
                "object": "invoice",
                "customer": "cus_test_1",
                "status": "paid" if kind != "invoice.payment_failed" else "open",
                "billing_reason": reason,
                "amount_paid": paid,
                "attempt_count": 1,
                "livemode": False,
                "parent": {
                    "type": "subscription_details",
                    "subscription_details": {
                        "subscription": sub,
                        "metadata": {"user_pk": str(user.pk), "pricing_id": ACADEMIC},
                    },
                },
            }
        },
    }


# --------------------------------------------------------------------------- #
# The upgrade control
# --------------------------------------------------------------------------- #
@pytest.mark.django_db(transaction=True)
def test_billing_offers_academic_and_general_upgrades_with_the_ssot_terms(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    http = SignedInHttp(real_http_server.url, _verified(django_user_model, "up-offer"))
    # Act
    html = http.get(BILLING).text
    # Assert
    markers = [
        f'data-plan-upgrade="{ACADEMIC}"',
        f'data-plan-upgrade="{GENERAL}"',
        'action="/billing/subscribe/checkout/"',
        "First month free",
        'data-credit-pack="pack-3usd"',
    ]
    assert [m for m in markers if m not in html] == []


@pytest.mark.django_db(transaction=True)
def test_pricing_links_to_the_upgrade_only_while_plans_are_open(
    real_http_server, plans_on
):
    # Arrange
    anonymous = SignedInHttp(real_http_server.url)
    # Act
    open_html = anonymous.get("/pricing/").text
    plans_on.STRIPE_SECRET_KEY = FAKE_LIVE_KEY
    closed_html = anonymous.get("/pricing/").text
    # Assert
    assert (
        "data-plan-upgrade-link" in open_html,
        "data-plan-upgrade-link" in closed_html,
    ) == (True, False)


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(defect="a live Stripe key must never open a paid plan")
def test_a_live_key_shows_no_upgrade_control_and_refuses_checkout(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    plans_on.STRIPE_SECRET_KEY = FAKE_LIVE_KEY
    http = SignedInHttp(real_http_server.url, _verified(django_user_model, "up-live"))
    # Act
    html = http.get(BILLING).text
    response = http.post("/billing/subscribe/checkout/", {"pricing_id": ACADEMIC})
    # Assert
    assert (
        "data-plan-upgrade=" in html,
        response.status_code,
        response.headers.get("Location", "").endswith(BILLING),
    ) == (False, 302, True)


@pytest.mark.django_db(transaction=True)
def test_checkout_for_an_unknown_plan_charges_nothing(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    http = SignedInHttp(
        real_http_server.url, _verified(django_user_model, "up-unknown")
    )
    # Act
    response = http.post("/billing/subscribe/checkout/", {"pricing_id": "nope"})
    page = http.get(BILLING)
    # Assert
    assert (response.status_code, "is not offered online" in page.text) == (302, True)


def test_subscription_checkout_asks_for_a_card_a_free_first_month_and_binds_the_plan(
    db, django_user_model, settings
):
    # Arrange
    from apps.infra.public_app.services.plan_checkout import session_parameters

    user = django_user_model.objects.create_user(
        username="up-params", email="up-params@example.com", password="x-1"
    )
    # Act
    params = session_parameters(
        user,
        pricing_id=ACADEMIC,
        price_id=PRICE_IDS[ACADEMIC],
        customer_id="",
        success_url="https://hub/s",
        cancel_url="https://hub/c",
    )
    # Assert
    from apps.infra.public_app.services.billing_provider import trial_days_for

    assert (
        params["mode"],
        params["line_items"],
        params["payment_method_collection"],
        params["subscription_data"]["trial_period_days"],
        params["subscription_data"]["metadata"],
        params["client_reference_id"],
        params["customer_email"],
    ) == (
        "subscription",
        [{"price": PRICE_IDS[ACADEMIC], "quantity": 1}],
        "always",
        trial_days_for(ACADEMIC),
        {"user_pk": str(user.pk), "pricing_id": ACADEMIC, "kind": "plan_subscription"},
        str(user.pk),
        "up-params@example.com",
    )


@pytest.mark.guards(defect="re-subscribing after a cancel must not restart the free month")
def test_a_second_subscription_has_no_free_first_month(db, django_user_model):
    # Arrange
    from apps.infra.public_app.services.plan_checkout import session_parameters

    user = django_user_model.objects.create_user(
        username="up-again", email="up-again@example.com", password="x-1"
    )
    # Act
    params = session_parameters(
        user,
        pricing_id=GENERAL,
        price_id=PRICE_IDS[GENERAL],
        customer_id="cus_test_again",
        success_url="https://hub/s",
        cancel_url="https://hub/c",
        first_subscription=False,
    )
    # Assert
    assert (
        "trial_period_days" in params["subscription_data"],
        params["customer"],
        "customer_email" in params,
    ) == (False, "cus_test_again", False)


# --------------------------------------------------------------------------- #
# The webhook lifecycle
# --------------------------------------------------------------------------- #
@pytest.mark.django_db(transaction=True)
def test_a_created_subscription_puts_the_account_on_the_plan_with_its_cap(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    user = _verified(django_user_model, "life-created")
    http = SignedInHttp(real_http_server.url, user)
    terms = _terms(ACADEMIC)
    # Act
    delivered = _deliver(real_http_server, _subscription(user, "evt_c1", "created"))
    html = http.get(BILLING).text
    # Assert
    assert (
        delivered.status_code,
        f'data-billing-current-plan="{ACADEMIC}"' in html,
        'data-billing-trial="first-month-free"' in html,
        f'data-billing-cap="{terms.default_cap_usd:.2f}"' in html,
        f'data-billing-cap-max="{terms.max_cap_usd:.2f}"' in html,
        'action="/billing/cancel/"' in html,
        "data-plan-upgrade=" in html,
    ) == (200, True, True, True, True, True, False)


@pytest.mark.django_db(transaction=True)
def test_api_me_reports_the_monthly_plan_an_agent_is_on(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    user = _verified(django_user_model, "life-me")
    http = SignedInHttp(real_http_server.url, user)
    before = http.get("/api/me/", allow_redirects=True).json()["plan"]
    # Act
    _deliver(real_http_server, _subscription(user, "evt_me0", "created"))
    after = http.get("/api/me/", allow_redirects=True).json()["plan"]
    # Assert
    assert (before, after) == ("free", "academic")


@pytest.mark.django_db(transaction=True)
def test_the_first_free_invoice_grants_the_plan_credit_exactly_once(
    real_http_server, plans_on, django_user_model
):
    # Arrange: Stripe sends invoice.paid AND invoice.payment_succeeded, and may retry
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "life-first")
    _deliver(real_http_server, _subscription(user, "evt_f0", "created"))
    paid = _invoice(user, "evt_f1", "in_first")
    # Act
    _deliver(real_http_server, paid)
    _deliver(real_http_server, paid)
    _deliver(
        real_http_server,
        _invoice(user, "evt_f2", "in_first", kind="invoice.payment_succeeded"),
    )
    # Assert
    assert (
        ledger.balance(user).grant_usd == _terms(ACADEMIC).included_compute_credit_usd
    )


@pytest.mark.django_db(transaction=True)
def test_a_renewal_replaces_the_unused_plan_credit_with_a_fresh_month(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "life-renew")
    _deliver(real_http_server, _subscription(user, "evt_r0", "created"))
    _deliver(real_http_server, _invoice(user, "evt_r1", "in_month1"))
    ledger.debit(user, Decimal("3"), idempotency_key="life-renew-use", operation_id="t")
    # Act
    _deliver(
        real_http_server,
        _invoice(user, "evt_r2", "in_month2", reason="subscription_cycle", paid=1_900),
    )
    # Assert
    included = _terms(ACADEMIC).included_compute_credit_usd
    kinds = [entry.kind for entry in ledger.history(user, limit=10)]
    assert (ledger.balance(user).grant_usd, kinds[:2]) == (
        included,
        ["grant", "expiry"],
    )


@pytest.mark.django_db(transaction=True)
def test_a_pack_invoice_without_a_subscription_grants_no_plan_credit(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    user = _verified(django_user_model, "life-packinv")
    before = ledger.balance(user).grant_usd
    event = _invoice(user, "evt_p1", "in_pack", reason="manual")
    event["data"]["object"]["parent"] = None
    # Act
    response = _deliver(real_http_server, event)
    # Assert
    assert (response.status_code, ledger.balance(user).grant_usd) == (200, before)


@pytest.mark.django_db(transaction=True)
def test_cancelling_shows_the_plan_ending_at_the_period_end(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    user = _verified(django_user_model, "life-cancel")
    http = SignedInHttp(real_http_server.url, user)
    _deliver(real_http_server, _subscription(user, "evt_x0", "created"))
    # Act
    _deliver(real_http_server, _subscription(user, "evt_x1", "updated", cancel=True))
    html = http.get(BILLING).text
    # Assert
    assert (
        'data-billing-renewal="ends"' in html,
        "it will not renew" in html,
        'action="/billing/cancel/"' in html,
    ) == (True, True, False)


@pytest.mark.django_db(transaction=True)
def test_a_deleted_subscription_returns_the_account_to_free(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    from apps.infra.spend_app.services import catalog

    user = _verified(django_user_model, "life-deleted")
    http = SignedInHttp(real_http_server.url, user)
    _deliver(real_http_server, _subscription(user, "evt_d0", "created"))
    # Act
    _deliver(
        real_http_server, _subscription(user, "evt_d1", "deleted", status="canceled")
    )
    html = http.get(BILLING).text
    # Assert
    assert (catalog.plan_id_for(user), f'data-plan-upgrade="{ACADEMIC}"' in html) == (
        catalog.FREE_PLAN_ID,
        True,
    )


@pytest.mark.django_db(transaction=True)
def test_a_failed_renewal_payment_puts_the_account_past_due(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    from apps.infra.spend_app.models import BillingAccountState

    user = _verified(django_user_model, "life-failed")
    _deliver(real_http_server, _subscription(user, "evt_pf0", "created"))
    # Act
    _deliver(
        real_http_server,
        _invoice(
            user,
            "evt_pf1",
            "in_failed",
            reason="subscription_cycle",
            kind="invoice.payment_failed",
        ),
    )
    # Assert
    assert BillingAccountState.objects.get(user=user).state == "past_due"


@pytest.mark.django_db(transaction=True)
def test_the_free_monthly_grant_is_not_added_while_a_plan_includes_credit(
    real_http_server, plans_on, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import grants, ledger

    user = _verified(django_user_model, "life-nofree")
    _deliver(
        real_http_server, _subscription(user, "evt_n0", "created", status="active")
    )
    _deliver(real_http_server, _invoice(user, "evt_n1", "in_n1"))
    # Act
    entry = grants.ensure_monthly_grant(user, period="2099-01")
    # Assert
    assert (entry, ledger.balance(user).grant_usd) == (
        None,
        _terms(ACADEMIC).included_compute_credit_usd,
    )
