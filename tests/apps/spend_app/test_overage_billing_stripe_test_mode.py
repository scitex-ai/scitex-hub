"""Overage on a real renewal invoice, against Stripe's own TEST mode.

Runs only with a Stripe TEST key in ``SCITEX_HUB_STRIPE_TEST_SECRET_KEY`` and
the Academic price id in ``SCITEX_HUB_STRIPE_PRICE_SUBSCRIPTION_STUDENT``
(never a live key: the module skips itself otherwise), so CI without
credentials collects and skips it. Nothing is mocked: a Stripe test clock
moves a real subscription to its renewal, Stripe opens the real draft
invoice, the Hub's webhook handler adds the period's overage to it, the clock
moves on, and Stripe finalizes and charges the test card. The events handed
to the handler carry the invoice exactly as Stripe returns it. Every Stripe
object lives on the test clock and is deleted with it.
"""

from __future__ import annotations

import os
import time
from decimal import Decimal

import pytest

KEY = os.environ.get("SCITEX_HUB_STRIPE_TEST_SECRET_KEY", "")
PRICE = os.environ.get("SCITEX_HUB_STRIPE_PRICE_SUBSCRIPTION_STUDENT", "")
ACADEMIC = "subscription-student"

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(
        not (KEY.startswith(("sk_test_", "rk_test_")) and PRICE),
        reason="needs a Stripe TEST key and the Academic test price",
    ),
]


@pytest.fixture
def stripe_api():
    import stripe

    stripe.api_key = KEY
    return stripe


@pytest.fixture
def clock(stripe_api):
    made = stripe_api.test_helpers.TestClock.create(
        frozen_time=int(time.time()), name="hub overage test"
    )
    yield made
    stripe_api.test_helpers.TestClock.delete(made.id)


def _advance(stripe, clock_id, to):
    stripe.test_helpers.TestClock.advance(clock_id, frozen_time=int(to))
    for _ in range(90):
        if stripe.test_helpers.TestClock.retrieve(clock_id).status == "ready":
            return
        time.sleep(2)
    raise AssertionError("the Stripe test clock did not finish advancing")


def _event(kind, obj):
    return {
        "id": f"evt_local_{kind}_{obj['id']}",
        "type": kind,
        "livemode": False,
        "data": {"object": obj},
    }


def _renewal(stripe, subscription_id, status):
    for invoice in stripe.Invoice.list(subscription=subscription_id, limit=10).data:
        if invoice.billing_reason == "subscription_cycle" and invoice.status == status:
            return invoice
    return None


def test_the_renewal_invoice_carries_the_overage_and_is_paid(
    stripe_api, clock, django_user_model, settings
):
    # Arrange: a trialing Academic plan on the test clock, usage past its credit
    from apps.infra.public_app.services.stripe_provider import StripeBillingProvider
    from apps.infra.spend_app.credit_models import OverageCharge
    from apps.infra.spend_app.credits import ledger

    settings.STRIPE_SECRET_KEY = KEY
    user = django_user_model.objects.create_user(
        username="overage-live-test", email="overage-live-test@example.com"
    )
    provider = StripeBillingProvider(secret_key=KEY, stripe_client=stripe_api)
    customer = stripe_api.Customer.create(test_clock=clock.id, email=user.email)
    card = stripe_api.PaymentMethod.attach("pm_card_visa", customer=customer.id)
    stripe_api.Customer.modify(
        customer.id, invoice_settings={"default_payment_method": card.id}
    )
    trial_end = clock.frozen_time + 86_400
    sub = stripe_api.Subscription.create(
        customer=customer.id,
        items=[{"price": PRICE}],
        trial_end=trial_end,
        metadata={"user_pk": str(user.pk), "pricing_id": ACADEMIC},
    )
    provider.handle_event(_event("customer.subscription.created", sub.to_dict()))
    used = ledger.debit(
        user, Decimal("2.37"), idempotency_key="overage-live-use", operation_id="t"
    ).shortfall_usd
    cents = int(used * 100)
    # Act 1: the trial ends; Stripe opens the renewal as a draft
    _advance(stripe_api, clock.id, trial_end + 120)
    draft = _renewal(stripe_api, sub.id, "draft")
    provider.handle_event(_event("invoice.created", draft.to_dict()))
    # Act 2: an hour later Stripe finalizes it and charges the card
    _advance(stripe_api, clock.id, trial_end + 3 * 3600)
    paid = _renewal(stripe_api, sub.id, "paid")
    provider.handle_event(_event("invoice.paid", paid.to_dict()))
    lines = stripe_api.Invoice.list_lines(paid.id, limit=20).data
    overage = [line for line in lines if line.amount == cents]
    row = OverageCharge.objects.get(user=user)
    # Assert
    assert (
        paid.id == draft.id,
        len(overage),
        "beyond the included credit" in overage[0].description,
        paid.amount_paid,
        row.status,
        row.invoice_id,
    ) == (
        True,
        1,
        True,
        sum(line.amount for line in lines),
        "paid",
        paid.id,
    )
