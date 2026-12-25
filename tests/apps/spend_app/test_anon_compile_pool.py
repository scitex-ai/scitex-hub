#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The anonymous compile pool: admission caps, member re-rating, booking, alerts.

Real SDK ``TierDecision``/``ApiCaller``/``ApiProblem``, the Hub's real
``ApiAdmission`` and ``ApiUsageMeter``, the real cache and PostgreSQL ledger.
The operation is a two-field record (``operation_id``, ``compute_cost``):
admission reads nothing else from it. No mocks (STX-NM001).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import pytest
from scitex_sdk.app.api_exec import ApiCaller, ApiProblem
from scitex_sdk.app.api_tier import TierDecision

from apps.infra.spend_app.services import anon_compile
from apps.infra.spend_app.services.api_admission import ApiAdmission

IP = "ip:203.0.113.9"


@dataclass(frozen=True)
class Op:
    operation_id: str = "writer.compiles.create"
    compute_cost: str = "heavy"


@pytest.fixture
def pool(settings):
    from django.core.cache import cache

    cache.clear()
    settings.ANON_COMPILE = {"enabled": True, "monthly_ceiling_usd": "1000"}
    settings.CREDITS = {
        "free_monthly_grant_usd": "1.00",
        "promotion_budget_usd": "40",
        "promotion_mode": "shadow",
        "operation_fees_usd": {"writer.compiles.create": "0.10"},
        "purchases_enabled": False,
        "packs": [],
    }
    return settings


def _anonymous(ip=IP):
    return ApiCaller(user=None, via="anonymous", token_id=ip, tier="public")


def _decision(*, sponsored=True, ip=IP, klass="public"):
    return TierDecision(
        priority_class=klass, entry=None, sponsored=sponsored, limits=None, rate_key=ip
    )


def _refusal(caller=None, decision=None) -> str:
    """``"<status> <code>"`` of the admission's refusal, or ``""`` if admitted."""
    try:
        ApiAdmission().admit(
            decision or _decision(), Op(), caller or _anonymous(), request=None
        )
    except ApiProblem as problem:
        return f"{problem.status} {problem.code}"
    return ""


def _finish(ip=IP):
    anon_compile.release(ip)


@pytest.mark.django_db
def test_anonymous_compiles_are_refused_while_the_flag_is_off(pool):
    # Arrange
    pool.ANON_COMPILE = {"enabled": False}
    # Act
    refusal = _refusal()
    # Assert
    assert refusal == "401 api.key_required"


@pytest.mark.django_db
def test_an_ip_gets_three_compiles_a_day_and_the_fourth_is_refused(pool):
    # Arrange
    admitted = []
    for _ in range(3):
        admitted.append(_refusal())
        _finish()
    # Act
    fourth = _refusal()
    # Assert
    assert (admitted, fourth) == (["", "", ""], "429 api.rate_limited")


@pytest.mark.django_db
def test_an_ip_runs_one_compile_at_a_time(pool):
    # Arrange
    _refusal()
    # Act
    second_while_running = _refusal()
    # Assert
    assert second_while_running == "429 api.rate_limited"


@pytest.mark.django_db
def test_another_ip_is_not_limited_by_the_first(pool):
    # Arrange
    _refusal()
    # Act
    other = _refusal(_anonymous("ip:198.51.100.4"), _decision(ip="ip:198.51.100.4"))
    # Assert
    assert other == ""


@pytest.mark.django_db
def test_the_monthly_ceiling_is_a_hard_stop_with_a_signup_link(pool):
    # Arrange: a 0.20 USD ceiling is two booked compiles
    from apps.infra.spend_app.credits import meter

    pool.ANON_COMPILE = {"enabled": True, "monthly_ceiling_usd": "0.20"}
    for i in range(2):
        meter.record_event(_event(f"req-ceiling-{i}", ip=f"ip:192.0.2.{i}"))
    # Act
    try:
        ApiAdmission().admit(_decision(), Op(), _anonymous(), request=None)
        refusal = None
    except ApiProblem as problem:
        refusal = problem
    # Assert
    assert (refusal.status, refusal.code, refusal.extra["link"]) == (
        429,
        "host.trial_pool_exhausted",
        "/auth/signup/",
    )


@pytest.mark.django_db
def test_a_member_is_rated_to_their_own_credit_not_the_pool(pool, django_user_model):
    # Arrange: a verified member with the monthly grant
    from apps.infra.auth_app.models import EmailVerification

    user = django_user_model.objects.create_user(
        username="anon-member", password="x", email="m@example.com"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    member = ApiCaller(user=user, via="token", token_id="tok1", tier="member")
    # Act
    decision = ApiAdmission().admit(
        _decision(klass="member", ip="token:tok1"), Op(), member, request=None
    )
    # Assert
    assert (decision.sponsored, decision.payer) == (False, "caller")


@pytest.mark.django_db
def test_a_member_without_credit_is_refused_with_402(pool, django_user_model):
    # Arrange: unverified, so no grant and no credit
    user = django_user_model.objects.create_user(
        username="anon-member-broke", password="x", email="b@example.com"
    )
    member = ApiCaller(user=user, via="token", token_id="tok2", tier="member")
    # Act
    refusal = _refusal(member, _decision(klass="member", ip="token:tok2"))
    # Assert
    assert refusal == "402 host.insufficient_credit"


def _event(request_id, *, ip=IP, **extra):
    return {
        "request_id": request_id,
        "operation_id": "writer.compiles.create",
        "token_id": ip,
        "user_id": None,
        "payer": "promotion",
        "sponsored": True,
        "usage_kind": "public_compute",
        "status": 202,
        "cpu_seconds": 0,
        "egress_bytes": 0,
        **extra,
    }


@pytest.mark.django_db
def test_an_anonymous_compile_is_booked_to_its_pool_at_list_price_without_the_ip(pool):
    # Arrange
    from apps.infra.spend_app.credits import meter

    # Act
    entry = meter.record_event(_event("req-book"))
    # Assert
    assert (
        entry.usage_kind,
        entry.rated_usd,
        entry.token_id,
        IP in str(entry.detail),
        len(entry.detail["client"]),
    ) == ("anonymous_compile", Decimal("0.100000"), "", False, 16)


@pytest.mark.django_db
def test_the_job_finished_event_frees_the_ips_slot(pool):
    # Arrange
    from apps.infra.spend_app.credits import meter

    _refusal()
    meter.record_event(_event("req-slot"))
    # Act
    meter.record_event(_event("req-slot", job_id="job-1", cpu_seconds=1))
    # Assert
    assert _refusal() == ""


@pytest.mark.django_db
def test_spending_over_the_daily_line_raises_one_soft_alert(pool):
    # Arrange: a 0.15 USD daily line is crossed by the second compile
    from apps.infra.spend_app.credit_models import PromotionAlert
    from apps.infra.spend_app.credits import meter

    pool.ANON_COMPILE = {"enabled": True, "daily_alert_usd": "0.15"}
    # Act
    for i in range(3):
        meter.record_event(_event(f"req-daily-{i}", ip=f"ip:192.0.2.{10 + i}"))
    # Assert
    assert (
        PromotionAlert.objects.filter(
            usage_kind__startswith="anonymous_compile:daily:"
        ).count()
        == 1
    )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
