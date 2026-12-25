"""A monthly plan's metered overage is billed to the card at each period end.

Real Postgres (pytest-django), the real webhook handler
(``StripeBillingProvider.handle_event``) fed events in the shape Stripe sends
(API 2026-11-18: an invoice names its subscription under
``parent.subscription_details``), and the real ledger, cap and admission code.
The only stand-in is the third-party Stripe SDK: a hand-rolled recorder passed
as ``stripe_client=`` (the pattern of test_stripe_card_setup.py), so no
request leaves the test. The same flow against Stripe's own TEST mode is
``test_overage_billing_stripe_test_mode.py`` and lifecycle step B12.

Amounts are never written as expectations here: they come from the debits the
test books and from the pricing SSOT (``gate.effective_cap``).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import Decimal

import pytest

pytestmark = pytest.mark.django_db

ACADEMIC = "subscription-student"
TEST_KEY = "sk_test_overage-unit-tests"  # pragma: allowlist secret
LIVE_KEY = "sk_live_overage-unit-tests"  # pragma: allowlist secret


# --------------------------------------------------------------------------- #
# The Stripe SDK stand-in: records every call, answers like Stripe
# --------------------------------------------------------------------------- #
class _Resource:
    def __init__(self, name, calls, answer):
        self._name, self._calls, self._answer = name, calls, answer

    def _record(self, verb, payload):
        self._calls.append((f"{self._name}.{verb}", payload))
        return self._answer(verb, payload)

    def create(self, **kw):
        return self._record("create", kw)

    def retrieve(self, sid, **kw):
        return self._record("retrieve", {"id": sid, **kw})

    def finalize_invoice(self, sid, **kw):
        return self._record("finalize_invoice", {"id": sid, **kw})

    def pay(self, sid, **kw):
        return self._record("pay", {"id": sid, **kw})


class RecordingStripe:
    def __init__(self):
        self.calls = []
        self.InvoiceItem = _Resource(
            "InvoiceItem", self.calls, lambda v, kw: {"id": f"ii_{len(self.calls)}"}
        )
        self.Invoice = _Resource(
            "Invoice",
            self.calls,
            lambda v, kw: {
                "id": kw.get("id") or "in_overage_own",
                "status": "open",
                "hosted_invoice_url": "https://invoice.stripe.com/i/test_overage",
            },
        )
        self.Subscription = _Resource(
            "Subscription",
            self.calls,
            lambda v, kw: {"id": kw.get("id"), "default_payment_method": "pm_card"},
        )

    def named(self, name):
        return [kw for n, kw in self.calls if n == name]


def _provider(stripe=None, key=TEST_KEY):
    from apps.infra.public_app.services.stripe_provider import StripeBillingProvider

    return StripeBillingProvider(
        secret_key=key, webhook_secret="whsec_x", stripe_client=stripe
    )


# --------------------------------------------------------------------------- #
# Events, in Stripe's shape
# --------------------------------------------------------------------------- #
def _invoice(user, invoice_id, *, status="draft", reason="subscription_cycle"):
    return {
        "id": invoice_id,
        "object": "invoice",
        "customer": "cus_test_1",
        "status": status,
        "billing_reason": reason,
        "created": int(time.time()) + 2,  # the period ends after the usage
        "amount_paid": 1900 if status == "paid" else 0,
        "hosted_invoice_url": f"https://invoice.stripe.com/i/{invoice_id}",
        "livemode": False,
        "parent": {
            "type": "subscription_details",
            "subscription_details": {
                "subscription": "sub_test_1",
                "metadata": {"user_pk": str(user.pk), "pricing_id": ACADEMIC},
            },
        },
    }


def _event(event_id, kind, obj):
    return {"id": event_id, "type": kind, "livemode": False, "data": {"object": obj}}


def _deliver(provider, event_id, kind, obj):
    provider.handle_event(_event(event_id, kind, obj))


def _use(user, usd, key):
    """Book usage the balance cannot cover (a metered plan runs past it)."""
    from apps.infra.spend_app.credits import ledger

    return ledger.debit(user, Decimal(usd), idempotency_key=key, operation_id="t")


def _cap(user):
    from apps.infra.spend_app.services import gate

    return gate.effective_cap(user, pricing_id=ACADEMIC)[0]


def _rows(user):
    from apps.infra.spend_app.credit_models import OverageCharge

    return list(OverageCharge.objects.filter(user=user).order_by("window_end"))


def _cents(usd) -> int:
    return int((Decimal(usd) * 100).to_integral_value(rounding="ROUND_DOWN"))


# --------------------------------------------------------------------------- #
# The renewal invoice carries the period's overage
# --------------------------------------------------------------------------- #
def test_the_renewal_draft_gets_one_line_for_the_period_overage(user, subscription):
    # Arrange
    stripe = RecordingStripe()
    used = _use(user, "2.345", "use-1").shortfall_usd
    # Act
    _deliver(_provider(stripe), "evt_c1", "invoice.created", _invoice(user, "in_r1"))
    line = stripe.named("InvoiceItem.create")
    # Assert
    assert (
        len(line),
        line[0]["invoice"],
        line[0]["amount"],
        line[0]["currency"],
        _rows(user)[0].status,
    ) == (1, "in_r1", _cents(used), "usd", "invoiced")


def test_the_line_names_the_period_and_the_cap(user, subscription):
    # Arrange
    stripe = RecordingStripe()
    _use(user, "1", "use-1")
    # Act
    _deliver(_provider(stripe), "evt_c1", "invoice.created", _invoice(user, "in_r1"))
    text = stripe.named("InvoiceItem.create")[0]["description"]
    # Assert
    assert ("beyond the included credit" in text, f"${_cap(user):.2f}" in text) == (
        True,
        True,
    )


def test_the_charge_never_exceeds_the_cap(user, subscription, cap):
    # Arrange
    cap("1.50")
    stripe = RecordingStripe()
    _use(user, "5", "use-1")
    # Act
    _deliver(_provider(stripe), "evt_c1", "invoice.created", _invoice(user, "in_r1"))
    row = _rows(user)[0]
    # Assert
    assert (
        stripe.named("InvoiceItem.create")[0]["amount"],
        row.billed_usd,
        row.metered_usd,
    ) == (150, Decimal("1.50"), Decimal("5"))


def test_one_period_is_charged_once_however_often_stripe_says_so(user, subscription):
    # Arrange: invoice.created retried, then both paid events of the invoice
    stripe = RecordingStripe()
    provider = _provider(stripe)
    _use(user, "3", "use-1")
    draft = _invoice(user, "in_r1")
    paid = _invoice(user, "in_r1", status="paid")
    # Act
    _deliver(provider, "evt_c1", "invoice.created", draft)
    _deliver(provider, "evt_c2", "invoice.created", draft)
    _deliver(provider, "evt_p1", "invoice.paid", paid)
    _deliver(provider, "evt_p2", "invoice.payment_succeeded", paid)
    # Assert
    assert (
        len(stripe.named("InvoiceItem.create")),
        [r.status for r in _rows(user)],
    ) == (1, ["paid"])


def test_the_stripe_line_carries_a_per_period_idempotency_key(user, subscription):
    # Arrange
    stripe = RecordingStripe()
    _use(user, "3", "use-1")
    # Act
    _deliver(_provider(stripe), "evt_c1", "invoice.created", _invoice(user, "in_r1"))
    # Assert
    assert (
        stripe.named("InvoiceItem.create")[0]["idempotency_key"]
        == "scitex-overage-invoice:in_r1-line"
    )


def test_a_period_within_the_included_credit_sends_nothing(user, subscription):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    stripe = RecordingStripe()
    ledger.grant(user, Decimal("5"), idempotency_key="g-1")
    _use(user, "2", "use-1")
    # Act
    _deliver(_provider(stripe), "evt_c1", "invoice.created", _invoice(user, "in_r1"))
    # Assert
    assert (stripe.calls, [r.status for r in _rows(user)]) == ([], ["nothing"])


def test_each_period_bills_only_its_own_usage(user, subscription):
    # Arrange
    stripe = RecordingStripe()
    provider = _provider(stripe)
    first = _use(user, "2", "use-1").shortfall_usd
    _deliver(provider, "evt_c1", "invoice.created", _invoice(user, "in_r1"))
    second = _use(user, "0.75", "use-2").shortfall_usd
    # Act
    _deliver(provider, "evt_c2", "invoice.created", _invoice(user, "in_r2"))
    rows = _rows(user)
    # Assert
    assert (
        [line["amount"] for line in stripe.named("InvoiceItem.create")],
        rows[1].window_start == rows[0].window_end,
    ) == ([_cents(first), _cents(second)], True)


def test_the_first_invoice_of_a_plan_closes_no_period(user, subscription):
    # Arrange
    stripe = RecordingStripe()
    _use(user, "2", "use-1")
    opening = _invoice(user, "in_first", reason="subscription_create")
    # Act
    _deliver(_provider(stripe), "evt_c1", "invoice.created", opening)
    # Assert
    assert (stripe.calls, _rows(user)) == ([], [])


# --------------------------------------------------------------------------- #
# When the renewal cannot carry it
# --------------------------------------------------------------------------- #
def test_a_renewal_finalized_at_once_gets_its_own_overage_invoice(user, subscription):
    # Arrange: no invoice.created was seen; the renewal arrives already paid
    stripe = RecordingStripe()
    used = _use(user, "4.2", "use-1").shortfall_usd
    # Act
    _deliver(
        _provider(stripe),
        "evt_p1",
        "invoice.paid",
        _invoice(user, "in_r1", status="paid"),
    )
    item = stripe.named("InvoiceItem.create")[0]
    invoice = stripe.named("Invoice.create")[0]
    # Assert
    assert (
        "invoice" in item,
        item["amount"],
        invoice["pending_invoice_items_behavior"],
        invoice["default_payment_method"],
        invoice["metadata"]["kind"],
        len(stripe.named("Invoice.finalize_invoice")),
        len(stripe.named("Invoice.pay")),
        _rows(user)[0].invoice_id,
    ) == (
        False,
        _cents(used),
        "include",
        "pm_card",
        "plan_overage",
        1,
        1,
        "in_overage_own",
    )


def test_a_plan_that_ends_is_charged_its_last_period(user, subscription):
    # Arrange
    stripe = RecordingStripe()
    used = _use(user, "1.25", "use-1").shortfall_usd
    ended = {
        "id": "sub_test_1",
        "object": "subscription",
        "customer": "cus_test_1",
        "status": "canceled",
        "ended_at": int(time.time()) + 2,  # the plan ends after the usage
        "metadata": {"user_pk": str(user.pk), "pricing_id": ACADEMIC},
        "items": {"data": []},
    }
    # Act
    _deliver(_provider(stripe), "evt_d1", "customer.subscription.deleted", ended)
    # Assert
    assert (
        stripe.named("InvoiceItem.create")[0]["amount"],
        _rows(user)[0].period_key,
    ) == (_cents(used), "final:sub_test_1")


def test_paying_the_overage_invoice_marks_the_period_paid(user, subscription):
    # Arrange
    stripe = RecordingStripe()
    provider = _provider(stripe)
    _use(user, "2", "use-1")
    _deliver(provider, "evt_p1", "invoice.paid", _invoice(user, "in_r1", status="paid"))
    own = {
        "id": "in_overage_own",
        "object": "invoice",
        "customer": "cus_test_1",
        "status": "paid",
        "billing_reason": "manual",
        "metadata": {"kind": "plan_overage"},
        "hosted_invoice_url": "https://invoice.stripe.com/i/own",
        "livemode": False,
        "parent": None,
    }
    # Act
    _deliver(provider, "evt_p2", "invoice.paid", own)
    row = _rows(user)[0]
    # Assert
    assert (row.status, row.hosted_invoice_url) == (
        "paid",
        "https://invoice.stripe.com/i/own",
    )


# --------------------------------------------------------------------------- #
# Live payments stay off; a provider error is kept for the retry
# --------------------------------------------------------------------------- #
@pytest.mark.guards(defect="a live Stripe key must never charge overage")
def test_a_live_key_holds_the_charge_and_sends_nothing(user, subscription):
    # Arrange
    stripe = RecordingStripe()
    _use(user, "3", "use-1")
    # Act
    _deliver(
        _provider(stripe, key=LIVE_KEY),
        "evt_c1",
        "invoice.created",
        _invoice(user, "in_r1"),
    )
    # Assert
    assert (stripe.calls, _rows(user)[0].status) == ([], "held")


def test_a_provider_error_leaves_the_period_pending_for_the_paid_event(
    user, subscription
):
    # Arrange: the draft line fails; the paid renewal charges it on its own
    class Refusing(RecordingStripe):
        def __init__(self):
            super().__init__()

            class _Items(_Resource):
                def create(self, **kw):
                    if "invoice" in kw:
                        raise RuntimeError("invoice is no longer a draft")
                    return _Resource.create(self, **kw)

            self.InvoiceItem = _Items(
                "InvoiceItem", self.calls, lambda v, kw: {"id": "ii_own"}
            )

    stripe = Refusing()
    provider = _provider(stripe)
    _use(user, "2", "use-1")
    _deliver(provider, "evt_c1", "invoice.created", _invoice(user, "in_r1"))
    pending = _rows(user)[0]
    # Act
    _deliver(provider, "evt_p1", "invoice.paid", _invoice(user, "in_r1", status="paid"))
    # Assert
    assert (
        pending.status,
        bool(pending.error),
        _rows(user)[0].status,
        _rows(user)[0].invoice_id,
    ) == ("pending", True, "invoiced", "in_overage_own")


# --------------------------------------------------------------------------- #
# Dunning: a failed payment pauses usage beyond the included credit
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class _Op:
    operation_id: str = "writer.compiles.create"
    compute_cost: str = "heavy"


def _admit(user) -> str:
    from scitex_sdk.app.api_exec import ApiCaller, ApiProblem
    from scitex_sdk.app.api_tier import TierDecision

    from apps.infra.spend_app.services.api_admission import ApiAdmission

    caller = ApiCaller(user=user, via="token", token_id="tok-ov", tier="member")
    decision = TierDecision(
        priority_class="member",
        entry=None,
        sponsored=False,
        limits=None,
        rate_key="token:tok-ov",
    )
    try:
        ApiAdmission().admit(decision, _Op(), caller, request=None)
    except ApiProblem as problem:
        return f"{problem.status} {problem.code}"
    return ""


def test_a_failed_renewal_marks_its_overage_failed_and_pauses_overage(
    user, subscription
):
    # Arrange
    subscription.status = "active"
    subscription.save()
    stripe = RecordingStripe()
    provider = _provider(stripe)
    _use(user, "2", "use-1")
    _deliver(provider, "evt_c1", "invoice.created", _invoice(user, "in_r1"))
    before = _admit(user)
    # Act
    _deliver(
        provider,
        "evt_f1",
        "invoice.payment_failed",
        _invoice(user, "in_r1", status="open"),
    )
    # Assert
    assert (before, _rows(user)[0].status, _admit(user)) == (
        "",
        "failed",
        "402 host.payment_past_due",
    )


def test_while_past_due_remaining_credit_still_runs(user, subscription):
    # Arrange
    from apps.infra.spend_app.credits import ledger

    subscription.status = "active"
    subscription.save()
    ledger.grant(user, Decimal("1"), idempotency_key="g-1")
    _deliver(
        _provider(RecordingStripe()),
        "evt_f1",
        "invoice.payment_failed",
        _invoice(user, "in_r1", status="open"),
    )
    # Act
    verdict = _admit(user)
    # Assert
    assert verdict == ""


def test_the_failed_payment_mail_says_overage_is_paused(user, subscription, mailoutbox):
    # Arrange
    event = _invoice(user, "in_r1", status="open")
    # Act
    _deliver(_provider(RecordingStripe()), "evt_f1", "invoice.payment_failed", event)
    # Assert
    assert "usage beyond the included credit is paused" in mailoutbox[0].body
