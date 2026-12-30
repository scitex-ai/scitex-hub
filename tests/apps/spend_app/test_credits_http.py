#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Free plan + prepaid credits over real HTTP: Billing page, closed card paths, pack webhook.

Every request crosses a real socket into a real Django server
(``real_http_server``) through sessions, CSRF and middleware. No mocks
(STX-NM001). Nothing here calls Stripe: the webhook events are signed locally
with the configured signing secret, exactly as Stripe signs them.
"""

from __future__ import annotations

import pytest
import requests

from ._credits_http import SignedInHttp, real_http_server, signed_webhook  # noqa: F401

BILLING = "/accounts/settings/billing/"
FAKE_TEST_KEY = "sk_test_not-a-real-key-for-http-tests"
WEBHOOK_SECRET = "whsec_credits-http-tests-only"  # pragma: allowlist secret
PACK = {"id": "pack-test", "credit_usd": "5.00", "price_usd": "5.00"}


@pytest.fixture
def credits_on(settings):
    settings.STRIPE_SECRET_KEY = FAKE_TEST_KEY
    settings.STRIPE_WEBHOOK_SECRET = WEBHOOK_SECRET
    settings.SUBSCRIPTIONS_ENABLED = False
    settings.CREDITS = {
        "free_monthly_grant_usd": "1.00",
        "promotion_budget_usd": "40",
        "promotion_mode": "shadow",
        "operation_fees_usd": {},
        "purchases_enabled": False,
        "packs": [PACK],
    }
    return settings


def _free_verified(django_user_model, username):
    from apps.infra.auth_app.models import EmailVerification
    from apps.infra.auth_app.onboarding import begin_social_signup, mark_activated

    user = django_user_model.objects.create_user(
        username=username, password="x-http-1", email=f"{username}@example.com"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    begin_social_signup(user, "email")
    mark_activated(user, pricing_id="subscription-free")
    return user


@pytest.mark.django_db(transaction=True)
def test_billing_shows_the_free_plan_balance_and_payments_coming_soon(
    real_http_server, credits_on, django_user_model
):
    # Arrange
    http = SignedInHttp(
        real_http_server.url, _free_verified(django_user_model, "bill-free")
    )
    # Act
    html = http.get(BILLING).text
    # Assert
    markers = [
        'data-billing-model="free-plus-credits"',
        'data-billing-plan="free"',
        'data-credit-total="1.0000"',
        'data-billing-purchases="coming-soon"',
        'data-credit-entry="grant"',
    ]
    assert [m for m in markers if m not in html] == []


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="Billing 'Add card' sent a Free account to /new/ instead of explaining"
)
def test_add_card_on_a_free_account_lands_on_billing_with_an_explanation(
    real_http_server, credits_on, django_user_model
):
    # Arrange
    http = SignedInHttp(
        real_http_server.url, _free_verified(django_user_model, "bill-card")
    )
    # Act
    response = http.post("/billing/start-setup/")
    page = http.get(BILLING)
    # Assert
    assert (
        response.status_code,
        response.headers["Location"].endswith(BILLING),
        "Subscribing to the monthly plan is coming soon" in page.text,
    ) == (302, True, True)


@pytest.mark.django_db(transaction=True)
def test_buying_credit_while_purchases_are_off_charges_nothing(
    real_http_server, credits_on, django_user_model
):
    # Arrange
    user = _free_verified(django_user_model, "bill-buy-off")
    http = SignedInHttp(real_http_server.url, user)
    # Act
    response = http.post("/accounts/settings/spend/credits/buy/", {"pack": PACK["id"]})
    page = http.get(BILLING)
    # Assert
    assert (response.status_code, "Payments are coming soon" in page.text) == (
        302,
        True,
    )


def _paid_session_event(
    user, event_id, *, amount_total=500, session_id="cs_test_http_pack"
):
    return {
        "id": event_id,
        "type": "checkout.session.completed",
        "livemode": False,
        "data": {
            "object": {
                "id": session_id,
                "object": "checkout.session",
                "mode": "payment",
                "payment_status": "paid",
                "status": "complete",
                "amount_total": amount_total,
                "currency": "usd",
                "client_reference_id": str(user.pk),
                "payment_intent": "pi_test_http",
                "invoice": None,
                "livemode": False,
                "metadata": {
                    "kind": "credit_pack",
                    "user_pk": str(user.pk),
                    "pack_id": PACK["id"],
                    "credit_usd": PACK["credit_usd"],
                    "price_cents": "500",
                },
            }
        },
    }


def _deliver(server, event):
    body, headers = signed_webhook(event, WEBHOOK_SECRET)
    return requests.post(
        server.url + "/billing/webhook/stripe/", data=body, headers=headers, timeout=60
    )


@pytest.mark.django_db(transaction=True)
def test_a_paid_pack_webhook_adds_paid_credit_once_even_if_delivered_twice(
    real_http_server, credits_on, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    user = _free_verified(django_user_model, "pack-twice")
    event = _paid_session_event(user, "evt_pack_twice")
    # Act
    first = _deliver(real_http_server, event)
    second = _deliver(real_http_server, event)
    # Assert
    assert (
        first.status_code,
        second.json()["processed"],
        str(ledger.balance(user).paid_usd),
    ) == (
        200,
        False,
        "5.000000",
    )


@pytest.mark.django_db(transaction=True)
def test_a_second_event_for_the_same_paid_session_adds_nothing(
    real_http_server, credits_on, django_user_model
):
    # Arrange: Stripe can send two different events for one session
    from apps.infra.spend_app.credits import ledger

    user = _free_verified(django_user_model, "pack-two-events")
    _deliver(real_http_server, _paid_session_event(user, "evt_pack_a"))
    # Act
    _deliver(real_http_server, _paid_session_event(user, "evt_pack_b"))
    # Assert
    assert str(ledger.balance(user).paid_usd) == "5.000000"


@pytest.mark.django_db(transaction=True)
def test_a_pack_paid_with_the_wrong_amount_is_not_credited(
    real_http_server, credits_on, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    user = _free_verified(django_user_model, "pack-wrong")
    # Act
    _deliver(
        real_http_server, _paid_session_event(user, "evt_pack_wrong", amount_total=100)
    )
    # Assert
    assert ledger.balance(user).paid_usd == 0


@pytest.mark.django_db(transaction=True)
def test_a_pack_webhook_with_a_bad_signature_is_rejected(
    real_http_server, credits_on, django_user_model
):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    user = _free_verified(django_user_model, "pack-forged")
    body, headers = signed_webhook(
        _paid_session_event(user, "evt_pack_forged"), "whsec_wrong"
    )
    # Act
    response = requests.post(
        real_http_server.url + "/billing/webhook/stripe/",
        data=body,
        headers=headers,
        timeout=60,
    )
    # Assert
    assert (response.status_code, ledger.balance(user).paid_usd) == (400, 0)


@pytest.mark.django_db(transaction=True)
def test_pricing_tells_the_free_plus_credits_story(real_http_server, credits_on):
    # Arrange
    anonymous = SignedInHttp(real_http_server.url)
    # Act
    html = anonymous.get("/pricing/").text
    # Assert
    # The free plan needs no card; the paid plans (card required) are
    # "coming soon" and offer no trial button (beta decision 2026-12-15).
    assert (
        "No card needed" in html,
        "Start your 30-day trial" in html,
        "Start free" in html,
    ) == (True, False, True)


@pytest.mark.django_db(transaction=True)
def test_billing_under_japanese_has_no_english_sentences(
    real_http_server, credits_on, django_user_model, compiled_catalogs
):
    # Arrange: brand names, the card number and amounts are the same in both languages
    import re

    http = SignedInHttp(
        real_http_server.url, _free_verified(django_user_model, "bill-ja")
    )
    # Act
    http.session.cookies.set("django_language", "ja")
    html = http.get(BILLING, headers={"Accept-Language": "ja"}).text
    main = html.split('data-billing-model="free-plus-credits"', 1)[1]
    main = main.split(">", 1)[1].split("</main>", 1)[0]
    main = re.sub(r"<(script|style)\b.*?</\1>", " ", main, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", main)
    # The account's own email domain (the eligibility check) is data, not copy.
    text = re.sub(r"\b[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", " ", text)
    leftovers = re.findall(r"\b(?!SciTeX|Stripe|Cloud|Hub|API|PDF)[A-Za-z]{4,}\b", text)
    # Assert
    assert leftovers == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
