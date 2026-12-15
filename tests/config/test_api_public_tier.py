#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The public light compute tier through the hub's real hooks (contract §12).

A stand-in leaf is served by the SDK's generic mount with the hub's own caller
(API keys), admission (credit gate, promotion budget) and meter (the prepaid
credit ledger):

- anonymous calls reach only public-tier operations, in the ``public`` class,
  and are booked to the promotion account (shadow: recorded, never refused);
- a key-only tier operation answers anonymous callers 401 ``api.key_required``;
- a key whose account holds purchased credit is ``paid`` and rated to itself;
- a metered member operation without credit is 402 ``host.insufficient_credit``;
- an exhausted promotion budget degrades sponsored calls only when enforced.
"""

from __future__ import annotations

import json
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import caches
from django.test import Client, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.spend_app.credit_models import CreditEntry
from apps.infra.spend_app.credits import ledger
from tests.config import _public_tier_leaf as leaf

PASSWORD = "TestPass123!"  # pragma: allowlist secret
HOOKS = dict(
    ROOT_URLCONF="tests.config._public_tier_leaf",
    SCITEX_API_PUBLIC_TIER=leaf.TIER,
    SCITEX_API_RATE_BUCKETS={"public": {"per_minute": 1000, "per_day": None}},
)


def _credits(mode="shadow", budget="40"):
    from django.conf import settings

    return {
        **getattr(settings, "CREDITS", {}),
        "promotion_mode": mode,
        "promotion_budget_usd": budget,
    }


class PublicTierTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.payer = User.objects.create_user(username="tier-paid", password=PASSWORD)
        cls.member = User.objects.create_user(username="tier-member", password=PASSWORD)
        ledger.purchase(cls.payer, Decimal("10"), idempotency_key="test-purchase-1")
        _k, cls.paid_key = APIKey.create_key(cls.payer, "agent", scopes=["*"])
        _k, cls.member_key = APIKey.create_key(cls.member, "agent", scopes=["*"])

    def setUp(self):
        overrides = override_settings(**HOOKS, CREDITS=_credits())
        overrides.enable()
        self.addCleanup(overrides.disable)
        caches["default"].clear()

    def _post(self, path, body, key=None):
        headers = {"HTTP_IDEMPOTENCY_KEY": "k-" + path + str(key)}
        if key:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {key}"
        return Client().post(
            path, json.dumps(body), content_type="application/json", **headers
        )

    def test_an_anonymous_caller_runs_a_public_tier_operation(self):
        # Arrange
        path = "/api/v1/probe/sums/run"
        # Act
        response = self._post(path, {"values": [1, 2]})
        # Assert
        assert (response.status_code, response['SciTeX-Priority-Class']) == (200, 'public')

    def test_an_anonymous_call_is_booked_to_the_promotion_account(self):
        # Arrange
        path = "/api/v1/probe/sums/run"
        # Act
        self._post(path, {"values": [1, 2]})
        # Assert
        assert CreditEntry.objects.filter(kind=CreditEntry.Kind.PROMOTION, usage_kind='public_compute', operation_id='probe.sums.run').count() == 1

    def test_a_key_only_operation_refuses_anonymous_callers(self):
        # Arrange
        path = "/api/v1/probe/renders"
        # Act
        response = self._post(path, {"values": [1]})
        # Assert
        assert (response.status_code, response.json()['code']) == (401, 'api.key_required')

    def test_any_key_may_call_a_key_only_operation(self):
        # Arrange
        path = "/api/v1/probe/renders"
        # Act
        response = self._post(path, {"values": [1]}, key=self.member_key)
        # Assert
        assert response.status_code == 201

    def test_purchased_credit_makes_the_caller_paid(self):
        # Arrange
        path = "/api/v1/probe/sums/run"
        # Act
        response = self._post(path, {"values": [1]}, key=self.paid_key)
        # Assert
        assert response['SciTeX-Priority-Class'] == 'paid'

    def test_a_member_operation_without_credit_is_a_402(self):
        # Arrange
        path = "/api/v1/probe/batches/run"
        # Act
        response = self._post(path, {"values": [1]}, key=self.member_key)
        # Assert
        assert (response.status_code, response.json()['code']) == (402, 'host.insufficient_credit')

    def test_a_member_operation_stays_closed_to_anonymous_callers(self):
        # Arrange
        path = "/api/v1/probe/batches/run"
        # Act
        response = self._post(path, {"values": [1]})
        # Assert
        assert response.status_code == 401

    def test_an_exhausted_budget_in_shadow_mode_degrades_nothing(self):
        # Arrange
        path = "/api/v1/probe/renders"
        # Act
        with override_settings(CREDITS=_credits(mode="shadow", budget="0")):
            response = self._post(path, {"values": [1]}, key=self.member_key)
        # Assert
        assert response.json()['data']['class'] == 'member'

    def test_an_exhausted_budget_when_enforced_degrades_to_public(self):
        # Arrange
        path = "/api/v1/probe/renders"
        # Act
        with override_settings(CREDITS=_credits(mode="enforce", budget="0")):
            response = self._post(path, {"values": [1]}, key=self.member_key)
        # Assert
        assert response.json()['data']['class'] == 'public'


def test_every_admitted_tier_operation_is_within_its_ceiling():
    # Arrange
    from scitex_sdk.app.api_ops import operations
    from scitex_sdk.app.api_serve import admitted_plugins
    from scitex_sdk.app.api_tier import public_tier

    tier = public_tier()
    # Act
    over = [
        op.operation_id
        for _ref, plugin in admitted_plugins()
        for op in operations(plugin)
        if tier.status(op)["reason"] == "exposure_ceiling"
    ]
    # Assert
    assert over == []
