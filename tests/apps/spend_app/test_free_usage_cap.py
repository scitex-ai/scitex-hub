"""The global monthly cap on free usage: promotion rows + grant-bucket debits.

Real SDK ``TierDecision``/``ApiCaller``/``ApiProblem``, the Hub's real
``ApiAdmission``, the real cache and PostgreSQL ledger written through the
ledger API. The operation is a two-field record (``operation_id``,
``compute_cost``): admission reads nothing else from it. No mocks.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import pytest
from scitex_sdk.app.api_exec import ApiCaller, ApiProblem
from scitex_sdk.app.api_tier import TierDecision

from apps.infra.spend_app.credits import free_cap, ledger, promotion
from apps.infra.spend_app.services.api_admission import ApiAdmission


@dataclass(frozen=True)
class Op:
    operation_id: str = "stats.tests.run"
    compute_cost: str = "standard"


@pytest.fixture
def capped(settings):
    from django.core.cache import cache

    cache.clear()
    settings.ANON_COMPILE = {"enabled": False}
    settings.CREDITS = {
        "free_monthly_grant_usd": "1.00",
        "promotion_budget_usd": "40",
        "promotion_mode": "shadow",
        "operation_fees_usd": {},
        "purchases_enabled": False,
        "packs": [],
        "free_usage_cap_usd": "1.00",
    }
    yield settings
    cache.clear()


def _decision(*, sponsored, klass):
    return TierDecision(
        priority_class=klass,
        entry=None,
        sponsored=sponsored,
        limits=None,
        rate_key="k",
    )


def _admit(caller, decision, op=None):
    """``"<status> <code>"`` of a refusal, or ``""`` when admitted."""
    try:
        ApiAdmission().admit(decision, op or Op(), caller, request=None)
    except ApiProblem as problem:
        return f"{problem.status} {problem.code}"
    return ""


def _member(user, token="tok"):
    return ApiCaller(user=user, via="token", token_id=token, tier="member")


def _anonymous():
    return ApiCaller(
        user=None, via="anonymous", token_id="ip:203.0.113.7", tier="public"
    )


def _spend_free(user, amount):
    ledger.grant(user, Decimal(amount), idempotency_key=f"g-{user.pk}")
    ledger.debit(
        user, Decimal(amount), idempotency_key=f"d-{user.pk}", operation_id="x.y.run"
    )


@pytest.mark.django_db
def test_free_usage_sums_promotion_rows_and_grant_draws_only(capped, django_user_model):
    # Arrange
    free = django_user_model.objects.create_user(username="cap-free")
    payer = django_user_model.objects.create_user(username="cap-payer")
    _spend_free(free, "0.30")
    promotion.record_promotion_usage(Decimal("0.20"), idempotency_key="p-1")
    ledger.purchase(payer, Decimal(5), idempotency_key="buy-payer")
    ledger.debit(payer, Decimal(2), idempotency_key="d-payer")
    # Act
    total = free_cap.free_usage_usd()
    # Assert
    assert total == Decimal("0.50")


@pytest.mark.django_db
def test_below_the_cap_free_calls_are_admitted(capped, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(username="cap-below")
    ledger.grant(user, Decimal(1), idempotency_key="g-below")
    # Act
    member = _admit(_member(user), _decision(sponsored=False, klass="member"))
    sponsored = _admit(_anonymous(), _decision(sponsored=True, klass="public"))
    # Assert
    assert (member, sponsored) == ("", "")


@pytest.mark.django_db
def test_at_the_cap_free_and_anonymous_calls_are_refused_with_the_reset_time(
    capped, django_user_model
):
    # Arrange
    spender = django_user_model.objects.create_user(username="cap-spender")
    _spend_free(spender, "1.00")
    user = django_user_model.objects.create_user(username="cap-late")
    ledger.grant(user, Decimal(1), idempotency_key="g-late")
    # Act
    try:
        ApiAdmission().admit(
            _decision(sponsored=True, klass="public"), Op(), _anonymous(), request=None
        )
        refusal = None
    except ApiProblem as problem:
        refusal = problem
    member = _admit(_member(user), _decision(sponsored=False, klass="member"))
    # Assert
    assert (
        refusal.status,
        refusal.code,
        int(refusal.headers["Retry-After"]) > 0,
        refusal.extra["resets_at"] == free_cap.resets_at_text(),
        member,
    ) == (
        429,
        "host.free_budget_exhausted",
        True,
        True,
        "429 host.free_budget_exhausted",
    )


@pytest.mark.django_db
def test_at_the_cap_a_caller_with_purchased_credit_is_unaffected(
    capped, django_user_model
):
    # Arrange
    spender = django_user_model.objects.create_user(username="cap-spender2")
    _spend_free(spender, "1.00")
    payer = django_user_model.objects.create_user(username="cap-paid")
    ledger.purchase(payer, Decimal(3), idempotency_key="buy-paid")
    # Act
    refusal = _admit(_member(payer), _decision(sponsored=False, klass="paid"))
    # Assert
    assert refusal == ""


@pytest.mark.django_db
def test_at_the_cap_a_light_member_call_still_runs(capped, django_user_model):
    # Arrange: reading one's own bill or a light call must keep working
    spender = django_user_model.objects.create_user(username="cap-spender3")
    _spend_free(spender, "1.00")
    user = django_user_model.objects.create_user(username="cap-light")
    # Act
    refusal = _admit(
        _member(user),
        _decision(sponsored=False, klass="member"),
        Op(operation_id="hub.credits.get", compute_cost="light"),
    )
    # Assert
    assert refusal == ""


@pytest.mark.django_db
def test_at_the_cap_an_anonymous_public_read_still_runs(capped):
    # Arrange
    promotion.record_promotion_usage(Decimal("1.00"), idempotency_key="p-full")
    # Act
    refusal = _admit(
        _anonymous(),
        _decision(sponsored=False, klass="public"),
        Op(operation_id="hub.prices.list", compute_cost="light"),
    )
    # Assert
    assert refusal == ""


@pytest.mark.django_db
def test_the_balance_says_the_free_budget_is_used_up(capped, client, django_user_model):
    # Arrange
    from apps.infra.accounts_app.models.api_key import APIKey

    spender = django_user_model.objects.create_user(username="cap-spender4")
    _spend_free(spender, "1.00")
    user = django_user_model.objects.create_user(username="cap-reader")
    _row, raw = APIKey.create_key(user, "r", scopes=["*:read"])
    # Act
    response = client.get("/api/v1/hub/credits/me", HTTP_AUTHORIZATION=f"Bearer {raw}")
    # Assert
    assert (response.status_code, response.json()["data"]["free_usage"]) == (
        200,
        {"cap_reached": True, "resets_at": free_cap.resets_at_text()},
    )
