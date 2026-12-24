"""Whoever reads "Nothing was charged" has paid nothing: the answer beside the ledger.

The SDK's own view, the Hub's meter and the real ledger, for a call over REST and
for one the assistant makes. The seconds a failed call used, and jobs that a fault of
ours ended: ``tests/apps/spend_app/test_our_faults_cost_nothing.py``.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.test import RequestFactory
from scitex_sdk.app.api_exec import ApiCaller
from scitex_sdk.app.api_serve import operation_of, operation_view

from apps.infra.hub_api import _faults
from apps.infra.llm_app.assistant.actions import ActionContext
from apps.infra.llm_app.assistant.app_operations import run_operation
from apps.infra.spend_app.credits import ledger

from ._paying_leaf import OPERATION, PLUGIN

pytestmark = pytest.mark.django_db

START = Decimal("5")
FEE = Decimal("0.10")
SAID = "Nothing was charged."


@pytest.fixture(name="payer")
def _payer(settings, django_user_model):
    user = django_user_model.objects.create_user("pays-for-calls")
    caller = ApiCaller(user=user, scopes=("*",), token_id="scitex_abc", tier="paid")
    settings.SCITEX_API_CALLER = lambda _request: caller
    settings.SCITEX_API_RATE_LIMITER = None
    settings.CREDITS = {
        "free_monthly_grant_usd": "0",
        "promotion_budget_usd": "40",
        "promotion_mode": "shadow",
        "operation_fees_usd": {OPERATION: str(FEE)},
        "purchases_enabled": False,
        "packs": [],
    }
    ledger.purchase(user, START, idempotency_key="start")
    return user


def _spent(user) -> Decimal:
    return START - ledger.balance(user).total_usd


def _rest(_user, end, package="clew"):
    view = _faults.told(operation_view(PLUGIN, PLUGIN.routes[0]), package)
    request = RequestFactory().post(
        "/api/v1/clew/claims/validate",
        json.dumps({"end": end}),
        content_type="application/json",
    )
    return json.loads(view(request).content)


def _chat(user, end, package="clew"):
    route = PLUGIN.routes[0]
    view = _faults.told(operation_view(PLUGIN, route), package)
    context = ActionContext(request=RequestFactory().post("/"), user=user)
    return run_operation(operation_of(PLUGIN, route), view, context, {"end": end}).data


WAYS = pytest.mark.parametrize("ask", [_rest, _chat])


@WAYS
@pytest.mark.parametrize("end", ["crash", "off"])
def test_a_fault_of_ours_says_it_and_takes_nothing(payer, ask, end):
    # Arrange
    # Act
    answer = ask(payer, end)
    # Assert
    assert (SAID in json.dumps(answer), answer["charged"], _spent(payer)) == (
        True,
        False,
        0,
    )


@WAYS
def test_the_same_call_is_paid_when_it_works(payer, ask):
    # Arrange
    # Act
    answer = ask(payer, "ok")
    # Assert
    assert (SAID in json.dumps(answer), _spent(payer)) == (False, FEE)


@WAYS
def test_a_crash_after_the_call_was_booked_gives_the_price_back(payer, ask):
    # Arrange: the call works and is booked, its answer cannot be finished
    # Act
    answer = ask(payer, "ok", package="compute")
    # Assert
    assert (SAID in json.dumps(answer), answer["charged"], _spent(payer)) == (
        True,
        False,
        0,
    )


def test_the_ledger_stays_whole_after_that(payer):
    # Arrange
    _rest(payer, "ok", package="compute")
    # Act
    wrong = ledger.verify_account(ledger.account_for(payer))
    # Assert
    assert wrong == []
