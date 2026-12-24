"""/api/v1/hub/spend-caps/me and the monthly cap on metered overage.

HTTP calls go through the Hub's full middleware and URLconf with real users
and real API keys; the admission checks use the real SDK ``TierDecision`` /
``ApiCaller`` and the Hub's real ``ApiAdmission`` over ledger rows written
through the ledger API. No mocks.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from scitex_sdk.app.api_exec import ApiCaller, ApiProblem
from scitex_sdk.app.api_tier import TierDecision

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.spend_app.credits import ledger
from apps.infra.spend_app.models import SpendControl
from apps.infra.spend_app.services import gate
from apps.infra.spend_app.services.api_admission import ApiAdmission

API = "/api/v1/hub/spend-caps"


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


def _monthly_plan():
    # A paid monthly plan (beta 2026-12-15: "academic" or "general").
    return override_settings(CLOUD_PLAN={**settings.CLOUD_PLAN, "id": "general"})


#: A catalog plan whose spend_cap allows usage beyond the included credit
#: (the Free plan's cap is 0 / 0: it has no overage).
PAID_PRICING_ID = "subscription-student"


def _subscribe(user):
    """A provider-confirmed subscription, so the catalog cap bounds are the paid plan's."""
    from apps.infra.public_app.billing_models import PlanSubscription

    PlanSubscription.objects.create(
        user=user,
        provider_subscription_id=f"sub_test_{user.pk}",
        pricing_id=PAID_PRICING_ID,
        status="active",
    )


@dataclass(frozen=True)
class Op:
    operation_id: str = "writer.compiles.create"
    compute_cost: str = "heavy"


def _admit(user) -> str:
    """``"<status> <code>"`` of the admission's refusal, or ``""`` if admitted."""
    caller = ApiCaller(user=user, via="token", token_id="tok-cap", tier="member")
    decision = TierDecision(
        priority_class="member",
        entry=None,
        sponsored=False,
        limits=None,
        rate_key="token:tok-cap",
    )
    try:
        ApiAdmission().admit(decision, Op(), caller, request=None)
    except ApiProblem as problem:
        return f"{problem.status} {problem.code}"
    return ""


class HubSpendCapsTest(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.user = User.objects.create_user(username="cap-holder")
        _subscribe(self.user)
        _row, self.raw = APIKey.create_key(
            self.user, "w", scopes=["*:read", "hub:spend-caps:write"]
        )

    def _patch(self, body, raw=None):
        return self.client.generic(
            "PATCH",
            f"{API}/me",
            json.dumps(body),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="cap-1",
            **_auth(raw or self.raw),
        )

    def test_the_cap_starts_at_the_plan_default(self):
        # Arrange
        _cap, _default, terms = gate.effective_cap(self.user)
        # Act
        data = self.client.get(f"{API}/me", **_auth(self.raw)).json()["data"]
        # Assert
        assert (
            data["monthly_cap_usd"],
            data["is_plan_default"],
            data["max_cap_usd"],
        ) == (str(terms.default_cap_usd), True, str(terms.max_cap_usd))

    def test_a_program_sets_its_cap(self):
        # Arrange
        body = {"monthly_cap_usd": "25"}
        # Act
        response = self._patch(body)
        stored = SpendControl.objects.get(user=self.user).monthly_cap_usd
        # Assert
        assert (
            response.status_code,
            response.json()["data"]["monthly_cap_usd"],
            response.json()["data"]["is_plan_default"],
            stored,
        ) == (200, "25.00", False, Decimal("25.00"))

    def test_a_cap_above_the_plan_maximum_is_refused(self):
        # Arrange
        _cap, _default, terms = gate.effective_cap(self.user)
        # Act
        response = self._patch({"monthly_cap_usd": str(terms.max_cap_usd + 1)})
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "hub.invalid_cap",
        )

    def test_null_returns_to_the_plan_default(self):
        # Arrange
        self._patch({"monthly_cap_usd": "25"})
        # Act
        response = self.client.generic(
            "PATCH",
            f"{API}/me",
            json.dumps({"monthly_cap_usd": None}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="cap-2",
            **_auth(self.raw),
        )
        # Assert
        assert response.json()["data"]["is_plan_default"] is True

    def test_a_read_only_key_cannot_change_the_cap(self):
        # Arrange
        _row, reader = APIKey.create_key(self.user, "r", scopes=["*:read"])
        # Act
        response = self._patch({"monthly_cap_usd": "5"}, raw=reader)
        # Assert
        assert response.status_code == 403

    def test_another_id_is_not_found(self):
        # Arrange
        other = User.objects.create_user(username="cap-other")
        # Act
        response = self.client.get(f"{API}/{other.pk}", **_auth(self.raw))
        # Assert
        assert response.status_code == 404

    def test_the_balance_reports_the_cap(self):
        # Arrange
        self._patch({"monthly_cap_usd": "7"})
        # Act
        data = self.client.get("/api/v1/hub/credits/me", **_auth(self.raw)).json()[
            "data"
        ]
        # Assert
        # The holder has a provider-confirmed monthly plan, whose overage is
        # metered up to the cap (beta 2026-12-15).
        assert (
            data["spend_cap"]["monthly_cap_usd"],
            data["spend_cap"]["overage_metered"],
        ) == ("7.00", True)


class MeteredOverageCapTest(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="cap-metered")
        _subscribe(self.user)

    def test_a_prepaid_plan_stops_at_a_zero_balance(self):
        # Arrange: the Free plan (no current subscription), no credit
        from apps.infra.public_app.billing_models import PlanSubscription

        PlanSubscription.objects.filter(user=self.user).update(status="canceled")
        # Act
        refusal = _admit(self.user)
        # Assert
        assert refusal == "402 host.insufficient_credit"

    def test_a_metered_plan_runs_past_a_zero_balance_under_its_cap(self):
        # Arrange
        with _monthly_plan():
            # Act
            refusal = _admit(self.user)
        # Assert
        assert refusal == ""

    def test_a_metered_plan_stops_at_its_cap(self):
        # Arrange: a 1.00 cap and 1.50 of usage the balance could not cover
        SpendControl.objects.create(user=self.user, monthly_cap_usd=Decimal("1.00"))
        ledger.debit(self.user, Decimal("1.50"), idempotency_key="cap-over")
        with _monthly_plan():
            # Act
            refusal = _admit(self.user)
        # Assert
        assert refusal == "402 host.spend_cap_reached"


class CapOnTopOfTheCreditTest(TestCase):
    """The cap limits what comes on top of the credit, down to a cap of zero."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="cap-zero")
        _subscribe(self.user)

    def _cap(self, usd):
        SpendControl.objects.create(user=self.user, monthly_cap_usd=Decimal(usd))

    def _credit(self, usd):
        ledger.grant(self.user, Decimal(usd), idempotency_key="cap-credit")

    def _use(self, usd, request="r1"):
        return ledger.debit(
            self.user, Decimal(usd), idempotency_key=f"api:{request}:call"
        )

    def _billed(self):
        """What the closed period puts on the invoice."""
        from apps.infra.public_app.billing_models import PlanSubscription
        from apps.infra.spend_app.credits import overage_billing

        sub = PlanSubscription.objects.get(user=self.user)
        return overage_billing.close_period(sub, period_key="cap-zero")[0].billed_usd

    def test_a_cap_of_zero_lets_calls_run_while_credit_is_left(self):
        # Arrange
        self._cap("0")
        self._credit("0.01")
        with _monthly_plan():
            # Act
            refusal = _admit(self.user)
        # Assert
        assert refusal == ""

    def test_a_cap_of_zero_stops_calls_when_the_credit_is_used_up(self):
        # Arrange
        self._cap("0")
        self._credit("0.01")
        self._use("0.01")
        with _monthly_plan():
            # Act
            refusal = _admit(self.user)
        # Assert
        assert refusal == "402 host.spend_cap_reached"

    def test_the_refusal_names_the_cap(self):
        # Arrange
        self._cap("0")
        with _monthly_plan(), self.assertRaises(ApiProblem) as raised:
            # Act
            ApiAdmission._require_under_spend_cap(self.user)
        # Assert
        assert "monthly spend cap of $0.00" in raised.exception.detail

    def test_credit_bought_after_the_cap_was_reached_is_used(self):
        # Arrange
        self._cap("1.00")
        self._use("1.50")
        self._credit("5.00")
        with _monthly_plan():
            # Act
            refusal = _admit(self.user)
        # Assert
        assert refusal == ""

    def test_the_call_that_uses_up_the_credit_costs_what_was_left(self):
        # Arrange
        from apps.infra.spend_app.credits import charged

        self._cap("0")
        self._credit("0.01")
        # Act
        self._use("0.10")
        with _monthly_plan():
            paid = charged.for_call("r1")
        # Assert
        assert (paid, ledger.balance(self.user).total_usd) == (
            Decimal("0.01"),
            Decimal("0"),
        )

    def test_nothing_is_billed_on_top_with_a_cap_of_zero(self):
        # Arrange
        self._cap("0")
        self._credit("0.01")
        self._use("0.10")
        # Act
        billed = self._billed()
        # Assert
        assert billed == 0

    def test_the_call_that_crosses_the_cap_is_billed_up_to_it(self):
        # Arrange: 0.01 of credit, 0.95 on top, then a call of 0.50 at a cap of 1.00
        from apps.infra.spend_app.credits import charged

        self._cap("1.00")
        self._credit("0.01")
        self._use("0.96")
        self._use("0.50", request="r2")
        # Act
        with _monthly_plan():
            paid = [charged.for_call("r1"), charged.for_call("r2")]
        # Assert
        assert (paid, self._billed()) == (
            [Decimal("0.96"), Decimal("0.05")],
            Decimal("1.00"),
        )

    def test_a_plan_that_ends_with_its_balance_charges_no_more_than_it(self):
        # Arrange
        from apps.infra.spend_app.credits import charged

        self.user = User.objects.create_user(username="cap-prepaid")  # no plan
        self._credit("0.01")
        # Act
        self._use("0.10")
        paid = charged.for_call("r1")
        # Assert
        assert paid == Decimal("0.01")
