"""The answer of a claim check names places inside the project only.

A stand-in claim check (``_quoting_leaf``) is served by the SDK's own view and
by the Hub's hosted MCP endpoint, and its real answers are read.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from django.test import RequestFactory, override_settings
from django.urls import path
from scitex_sdk.app.api_exec import ApiCaller
from scitex_sdk.app.api_mcp_http import McpHooks, McpHttpRequest
from scitex_sdk.app.api_serve import operation_view

from apps.infra.hub_api._hosted_mcp import HubMcp
from apps.infra.hub_api._outbound import ELSEWHERE, guarded, without_places

from ._quoting_leaf import OUTSIDE, PLUGIN

CALLER = ApiCaller(
    user=SimpleNamespace(pk=1, is_authenticated=True, is_staff=True, username="reader"),
    scopes=("*",),
    via="token",
    tier="member",
)


def _caller(_request):
    return CALLER


def _rest(body: dict) -> str:
    pattern = guarded(path("claims/validate", operation_view(PLUGIN, PLUGIN.routes[0])))
    request = RequestFactory().post(
        "/api/v1/clew/claims/validate",
        json.dumps(body),
        content_type="application/json",
    )
    with override_settings(
        SCITEX_API_CALLER=_caller, SCITEX_API_RATE_LIMITER=None, SCITEX_API_METER=None
    ):
        return pattern.callback(request).content.decode()


def _mcp(arguments: dict) -> str:
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "clew_claims_validate", "arguments": arguments},
    }
    request = McpHttpRequest(
        method="POST",
        headers={"authorization": "Bearer x"},
        body=json.dumps(message).encode(),
        native=RequestFactory().post("/api/v1/mcp"),
        origin="http://testserver",
    )
    answer = HubMcp([PLUGIN]).handle(request, McpHooks(authenticate=_caller))
    return answer.body.decode()


@pytest.mark.django_db
@pytest.mark.parametrize("ask", [_rest, _mcp])
@pytest.mark.parametrize("body", [{}, {"fail": True}])
def test_no_place_outside_the_project_is_in_the_answer(ask, body):
    # Arrange
    unwanted = OUTSIDE
    # Act
    answer = ask(body)
    # Assert
    assert ([part for part in unwanted if part in answer], ELSEWHERE in answer) == (
        [],
        True,
    )


@pytest.mark.django_db
@pytest.mark.parametrize("ask", [_rest, _mcp])
def test_what_is_no_place_stays_in_the_answer(ask):
    # Arrange
    wanted = (
        "paper/main.tex:L3",
        "/test/auc",
        "https://example.org/docs/claims",
        "5 mg/kg/day",
    )
    # Act
    answer = ask({})
    # Assert
    assert [part for part in wanted if part not in answer] == []


@pytest.mark.parametrize(
    "text",
    ["and/or", "/auc", "10.1000/abc/def", "~/notes/today", "../data/a.csv", "1/2/3"],
)
def test_a_text_without_an_absolute_place_is_unchanged(text):
    # Arrange
    value = {"a": [text]}
    # Act
    answer = without_places(value)
    # Assert
    assert answer == value


def test_the_claim_operations_are_mounted_with_the_rule():
    # Arrange
    from config.urls_v1 import v1_urlpatterns

    # Act
    modules = {
        p.callback.__wrapped__.__code__.co_filename.rsplit("/", 1)[-1]
        for p in v1_urlpatterns()
        if str(p.pattern).startswith("api/v1/clew/")
    }
    # Assert
    assert modules == {"_outbound.py"}
