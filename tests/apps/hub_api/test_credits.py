"""/api/v1/hub/credits, credit-entries, usage-totals, prices: an API caller reads its bill.

Every call goes over HTTP through the Hub's full middleware and URLconf, with
real users, real API keys and ledger rows written through the real ledger API
(``spend_app.credits.ledger``): no handler is called directly.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.spend_app.credit_models import CreditEntry
from apps.infra.spend_app.credits import ledger

API = "/api/v1/hub"
COMPILE = "writer.compiles.create"
STATS = "stats.tests.run"


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


def _iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _debit(user, amount, request_id, *, token_id, operation_id, status=200):
    ledger.debit(
        user,
        Decimal(amount),
        idempotency_key=f"api:{request_id}:call",
        token_id=token_id,
        operation_id=operation_id,
        request_id=request_id,
        detail={"status": status},
    )


class HubCreditsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(username="cred-alice")
        cls.bob = User.objects.create_user(username="cred-bob")
        cls.alice_ci, cls.alice_ci_raw = APIKey.create_key(
            cls.alice, "ci", scopes=["*:read"]
        )
        cls.alice_bot, cls.alice_bot_raw = APIKey.create_key(
            cls.alice, "bot", scopes=["hub:credits:read", "hub:credit-entries:read"]
        )
        cls.bob_key, cls.bob_raw = APIKey.create_key(cls.bob, "b", scopes=["*:read"])
        ledger.grant(cls.alice, Decimal("1.00"), idempotency_key="t-grant-alice")
        ledger.purchase(cls.alice, Decimal("10.00"), idempotency_key="t-buy-alice")
        ci, bot = cls.alice_ci.key_prefix, cls.alice_bot.key_prefix
        # 0.30 from the grant bucket, then the rest of the grant + paid credit.
        _debit(cls.alice, "0.30", "r-a1", token_id=ci, operation_id=COMPILE)
        _debit(cls.alice, "0.90", "r-a2", token_id=ci, operation_id=COMPILE)
        _debit(cls.alice, "0", "r-a3", token_id=bot, operation_id=STATS, status=500)
        ledger.purchase(cls.bob, Decimal("3.00"), idempotency_key="t-buy-bob")
        _debit(
            cls.bob,
            "0.50",
            "r-b1",
            token_id=cls.bob_key.key_prefix,
            operation_id=COMPILE,
        )

    def setUp(self):
        self.client = Client()

    def _get(self, path, raw=None, **query):
        headers = _auth(raw) if raw else {}
        return self.client.get(f"{API}/{path}", query, **headers)

    # ---------------------------------------------------------------- balance
    def test_the_balance_is_split_into_free_grant_and_paid_credit(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        response = self._get("credits/me", self.alice_ci_raw)
        data = response.json()["data"]
        # Assert
        assert (
            response.status_code,
            data["grant_usd"],
            data["paid_usd"],
            data["total_usd"],
            data["currency"],
            data["purchase_available"],
            data["billing_url"].endswith("/accounts/settings/billing/"),
            data["billing_url"].startswith("http"),
        ) == (200, "0.000000", "9.800000", "9.800000", "USD", False, True, True)

    def test_another_accounts_balance_is_not_found(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        response = self._get(f"credits/{self.alice.pk}", self.bob_raw)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.not_found",
        )

    def test_the_balance_needs_a_credential(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        response = self._get("credits/me")
        # Assert
        assert response.status_code == 401

    def test_a_key_without_the_credits_scope_is_refused(self):
        # Arrange
        _row, raw = APIKey.create_key(self.alice, "narrow", scopes=["hub:users:read"])
        # Act
        response = self._get("credits/me", raw)
        # Assert
        assert response.status_code == 403

    # ---------------------------------------------------------------- entries
    def test_entries_are_the_callers_own_newest_first(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        response = self._get("credit-entries", self.alice_ci_raw)
        rows = response.json()["data"]
        # Assert
        assert (
            response.status_code,
            [r["kind"] for r in rows],
            [r["request_id"] for r in rows if r["kind"] == "debit"],
        ) == (
            200,
            ["debit", "debit", "debit", "purchase", "grant"],
            ["r-a3", "r-a2", "r-a1"],
        )

    def test_a_usage_row_carries_its_key_operation_outcome_and_amounts(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        rows = self._get("credit-entries", self.alice_ci_raw, kind="debit").json()[
            "data"
        ]
        by_request = {r["request_id"]: r for r in rows}
        a2, a3 = by_request["r-a2"], by_request["r-a3"]
        # Assert
        assert (
            a2["token_id"],
            a2["operation_id"],
            a2["status"],
            a2["outcome"],
            a2["rated_usd"],
            a2["grant_delta_usd"],
            a2["paid_delta_usd"],
            a3["outcome"],
            a3["rated_usd"],
            a2["created_at"].endswith("Z"),
        ) == (
            self.alice_ci.key_prefix,
            COMPILE,
            200,
            "succeeded",
            "0.900000",
            "-0.700000",
            "-0.200000",
            "failed",
            "0.000000",
            True,
        )

    def test_entries_filter_by_token_and_operation(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        by_token = self._get(
            "credit-entries", self.alice_ci_raw, token=self.alice_bot.key_prefix
        ).json()["data"]
        by_op = self._get(
            "credit-entries", self.alice_ci_raw, operation_id=COMPILE
        ).json()["data"]
        # Assert
        assert (
            [r["request_id"] for r in by_token],
            [r["request_id"] for r in by_op],
        ) == (["r-a3"], ["r-a2", "r-a1"])

    def test_entries_filter_by_period(self):
        # Arrange
        future = _iso(timezone.now() + timedelta(days=1))
        past = _iso(timezone.now() - timedelta(days=1))
        # Act
        after = self._get("credit-entries", self.alice_ci_raw, since=future)
        before = self._get("credit-entries", self.alice_ci_raw, until=past)
        window = self._get(
            "credit-entries", self.alice_ci_raw, since=past, until=future
        )
        # Assert
        assert (
            after.json()["data"],
            before.json()["data"],
            len(window.json()["data"]),
        ) == ([], [], 5)

    def test_a_naive_timestamp_is_refused(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        response = self._get(
            "credit-entries", self.alice_ci_raw, since="2027-01-01T00:00:00"
        )
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "api.invalid_parameter",
        )

    def test_entries_page_with_a_cursor(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        first = self._get("credit-entries", self.alice_ci_raw, limit=2).json()
        second = self._get(
            "credit-entries", self.alice_ci_raw, limit=2, cursor=first["next_cursor"]
        ).json()
        # Assert
        assert (
            first["has_more"],
            first["total"],
            [r["request_id"] for r in first["data"]],
            [r["request_id"] for r in second["data"]],
        ) == (True, 5, ["r-a3", "r-a2"], ["r-a1", None])

    def test_another_users_rows_are_never_listed(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act: Bob asks for Alice's key and for everything.
        theirs = self._get(
            "credit-entries", self.bob_raw, token=self.alice_ci.key_prefix
        ).json()["data"]
        mine = self._get("credit-entries", self.bob_raw).json()["data"]
        totals = self._get("usage-totals", self.bob_raw).json()["data"]
        # Assert
        assert (
            theirs,
            [r["request_id"] for r in mine],
            [(t["token_id"], t["calls"]) for t in totals],
        ) == ([], ["r-b1", None], [(self.bob_key.key_prefix, 1)])

    # ----------------------------------------------------------- usage totals
    def test_usage_totals_per_key(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        response = self._get("usage-totals", self.alice_ci_raw)
        rows = response.json()["data"]
        # Assert
        assert (
            response.status_code,
            [
                (
                    r["token_id"],
                    r["token_name"],
                    r["calls"],
                    r["rated_usd"],
                    r["from_grant_usd"],
                    r["from_paid_usd"],
                )
                for r in rows
            ],
        ) == (
            200,
            [
                (self.alice_ci.key_prefix, "ci", 2, "1.200000", "1.000000", "0.200000"),
                (
                    self.alice_bot.key_prefix,
                    "bot",
                    1,
                    "0.000000",
                    "0.000000",
                    "0.000000",
                ),
            ],
        )

    def test_usage_totals_per_key_and_operation(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        rows = self._get(
            "usage-totals", self.alice_ci_raw, group_by="token_operation"
        ).json()["data"]
        # Assert
        assert [(r["token_id"], r["operation_id"], r["calls"]) for r in rows] == [
            (self.alice_ci.key_prefix, COMPILE, 2),
            (self.alice_bot.key_prefix, STATS, 1),
        ]

    def test_usage_totals_default_to_this_month_and_say_so(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        rows = self._get("usage-totals", self.alice_ci_raw).json()["data"]
        now = timezone.now()
        # Assert
        assert (rows[0]["since"], rows[0]["until"]) == (
            now.strftime("%Y-%m-01T00:00:00Z"),
            None,
        )

    def test_usage_totals_refuse_an_unknown_grouping(self):
        # Arrange: the users, keys and ledger rows of setUpTestData
        # Act
        response = self._get("usage-totals", self.alice_ci_raw, group_by="colour")
        # Assert
        assert response.status_code == 400

    # ------------------------------------------------------------------ prices
    def test_the_price_list_is_public_and_read_from_the_rate_card(self):
        # Arrange
        from apps.infra.spend_app.services.catalog import rates

        card = rates()
        # Act
        response = self._get("prices")
        rows = {r["id"]: r for r in response.json()["data"]}
        # Assert
        assert (
            response.status_code,
            Decimal(rows["compute.cpu-unit-hour"]["amount_usd"]),
            Decimal(rows["egress.gb"]["amount_usd"]),
            Decimal(rows[f"operation-fee.{COMPILE}"]["amount_usd"]),
            rows[f"operation-fee.{COMPILE}"]["operation_id"],
            rows["compute.cpu-unit-hour"]["currency"],
        ) == (
            200,
            card.cpu_unit_hour_usd,
            card.egress_gb_usd,
            Decimal("0.10"),
            COMPILE,
            "USD",
        )

    # -------------------------------------------------------------- metering
    def test_reading_the_bill_books_nothing(self):
        # Arrange
        before = CreditEntry.objects.count()
        # Act
        statuses = [
            self._get("credits/me", self.alice_ci_raw).status_code,
            self._get("credit-entries", self.alice_ci_raw).status_code,
            self._get("usage-totals", self.alice_ci_raw).status_code,
            self._get("prices", self.alice_ci_raw).status_code,
        ]
        # Assert
        assert (statuses, CreditEntry.objects.count()) == ([200] * 4, before)

    def test_reading_the_bill_works_at_a_zero_balance(self):
        # Arrange
        carol = User.objects.create_user(username="cred-carol")
        _row, raw = APIKey.create_key(carol, "c", scopes=["*:read"])
        # Act
        response = self._get("credits/me", raw)
        # Assert
        assert (response.status_code, response.json()["data"]["total_usd"]) == (
            200,
            "0.000000",
        )


class HubCreditsPlanAndPricesTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username="cred-plan")
        _row, self.raw = APIKey.create_key(self.user, "p", scopes=["*:read"])

    def test_the_balance_names_the_plan_from_cloud_plan(self):
        # Arrange
        from apps.infra.public_app.plan_facts import plan_facts

        facts = plan_facts(self.user)
        # Act
        data = self.client.get(f"{API}/credits/me", **_auth(self.raw)).json()["data"]
        # Assert
        assert (
            data["plan"]["id"],
            data["plan"]["name"],
            data["plan"]["overage"],
            data["period"]["start"].endswith("T00:00:00Z"),
            data["period"]["calls"],
        ) == (facts.id, facts.free.name, facts.free.overage, True, 0)

    def test_the_price_list_carries_every_plan_and_pack(self):
        # Arrange
        from apps.infra.public_app.plan_facts import plan_facts

        facts = plan_facts()
        # Act
        rows = self.client.get(f"{API}/prices").json()["data"]
        ids = {r["id"] for r in rows}
        packs = {r["id"]: r for r in rows if r["kind"] == "credit_pack"}
        # Assert
        assert (
            {f"plan.{p.id}" for p in facts.plans} <= ids,
            sorted(packs),
            [Decimal(packs[f"credit-pack.{p.id}"]["credit_usd"]) for p in facts.packs],
        ) == (
            True,
            sorted(f"credit-pack.{p.id}" for p in facts.packs),
            [p.credit_usd for p in facts.packs],
        )


def test_every_billing_read_is_unbooked_by_the_meter():
    # Arrange
    from apps.infra.hub_api import (
        _academic_eligibility,
        _assistant_settings,
        _assistant_usage,
        _credits,
        _spend_caps,
    )
    from apps.infra.spend_app.credits.meter import UNBOOKED_OPERATIONS

    # Act: the assistant pane's monthly usage is a bill read too, and limiting
    # the assistant costs nothing.
    ops = (
        *_credits.OPERATIONS,
        *_spend_caps.OPERATIONS,
        *_academic_eligibility.OPERATIONS,
        *_assistant_usage.OPERATIONS,
        *_assistant_settings.OPERATIONS,
    )
    ids = {op.operation_id for op in ops}
    # Assert
    assert ids == set(UNBOOKED_OPERATIONS)
