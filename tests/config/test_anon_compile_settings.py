#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The anonymous compile pool's deploy settings (``settings_api_tier``).

- ``ANON_COMPILE["enabled"]`` is OFF unless the environment turns it on;
- while off, the Hub's real admission refuses an anonymous compile (401);
- the ``pdf-compile-anon`` profile parses through scitex-sdk's real tier;
- PDF compile stays out of the public tier whether the flag is on or off, so
  no anonymous caller reaches the paid compile through the tier.

The settings module is re-imported under a real environment (it only defines
dicts). No mocks (STX-NM001/NM002).
"""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from decimal import Decimal

import pytest
from scitex_sdk.app.api_exec import ApiCaller, ApiProblem
from scitex_sdk.app.api_tier import PublicTier, TierDecision
from scitex_sdk.app.api_tier._decision import anonymous_allowed

from apps.infra.spend_app.services.api_admission import ApiAdmission
from config.settings import settings_api_tier

FLAG = "SCITEX_HUB_ANON_COMPILE_ENABLED"
CEILING = "SCITEX_HUB_ANON_COMPILE_MONTHLY_USD"
COMPILE = "writer.compiles.create"
IP = "ip:203.0.113.7"


@dataclass(frozen=True)
class Op:
    """The fields the tier and admission read from an operation."""

    operation_id: str = COMPILE
    compute_cost: str = "heavy"
    exposure: str = "public_eligible"
    public: bool = False


@pytest.fixture
def load_tier():
    """``settings_api_tier`` re-imported under the given environment values."""
    saved = {name: os.environ.get(name) for name in (FLAG, CEILING)}

    def load(**env):
        for name in (FLAG, CEILING):
            value = env.get(name)
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        return importlib.reload(settings_api_tier)

    yield load
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    importlib.reload(settings_api_tier)


def _refusal() -> str:
    """``"<status> <code>"`` of the real admission's refusal, or ``""``."""
    caller = ApiCaller(user=None, via="anonymous", token_id=IP, tier="public")
    decision = TierDecision(
        priority_class="public", entry=None, sponsored=True, limits=None, rate_key=IP
    )
    try:
        ApiAdmission().admit(decision, Op(), caller, request=None)
    except ApiProblem as problem:
        return f"{problem.status} {problem.code}"
    return ""


@pytest.mark.parametrize("flag", [None, "", "0", "false", "off", "enabled"])
def test_the_pool_is_off_unless_the_environment_turns_it_on(load_tier, flag):
    # Arrange
    module = load_tier(**{FLAG: flag})
    # Act
    enabled = module.ANON_COMPILE["enabled"]
    # Assert
    assert enabled is False


@pytest.mark.parametrize("flag", ["1", "true", "YES", " on "])
def test_the_environment_turns_the_pool_on(load_tier, flag):
    # Arrange
    module = load_tier(**{FLAG: flag})
    # Act
    enabled = module.ANON_COMPILE["enabled"]
    # Assert
    assert enabled is True


def test_the_pool_settings_have_the_shape_the_pool_reads(load_tier):
    # Arrange
    conf = load_tier().ANON_COMPILE
    # Act
    shape = (
        Decimal(conf["monthly_ceiling_usd"]),
        Decimal(conf["daily_alert_usd"]),
        conf["per_ip_per_day"],
        conf["per_ip_concurrent"],
    )
    # Assert
    assert shape == (Decimal("1000"), Decimal("50"), 3, 1)


def test_the_monthly_ceiling_is_overridable_by_the_environment(load_tier):
    # Arrange
    module = load_tier(**{CEILING: "250"})
    # Act
    ceiling = module.ANON_COMPILE["monthly_ceiling_usd"]
    # Assert
    assert ceiling == "250"


@pytest.mark.parametrize("flag", [None, "1"])
def test_pdf_compile_stays_out_of_the_public_tier_whatever_the_flag(load_tier, flag):
    # Arrange
    module = load_tier(**{FLAG: flag})
    # Act
    allowed, _entry = anonymous_allowed(Op(), PublicTier(module.SCITEX_API_PUBLIC_TIER))
    # Assert
    assert (COMPILE in module.SCITEX_API_PUBLIC_TIER, allowed) == (False, False)


def test_the_anon_profile_parses_through_the_sdk_tier(settings, load_tier):
    # Arrange
    settings.SCITEX_API_LIMITS_PROFILES = load_tier().SCITEX_API_LIMITS_PROFILES
    tier = PublicTier({"probe.anon": {"public": True, "limits": "pdf-compile-anon"}})
    # Act
    limits = tier.entry(Op(operation_id="probe.anon")).limits
    # Assert
    assert (
        limits.asynchronous,
        limits.wall_seconds,
        limits.get("max_pages"),
        limits.get("slots"),
    ) == (True, 60.0, 10, 1)


@pytest.mark.django_db
def test_an_anonymous_compile_is_refused_while_the_flag_is_off(settings, load_tier):
    # The admission checks the monthly free-usage cap first, which reads the
    # credit ledger (an empty ledger is under the cap).
    # Arrange
    settings.ANON_COMPILE = load_tier().ANON_COMPILE
    # Act
    refusal = _refusal()
    # Assert
    assert refusal == "401 api.key_required"
