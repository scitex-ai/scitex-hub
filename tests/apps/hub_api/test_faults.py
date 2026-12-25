"""A failed call says whose fault it was, the same way over REST and MCP."""

from __future__ import annotations

import json

import pytest
from django.http import HttpResponse
from django.test import Client, RequestFactory
from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_mcp_http import McpHooks, McpHttpRequest

from apps.infra.hub_api import _faults
from apps.infra.hub_api._hosted_mcp import HubMcp

from ._quoting_leaf import PLUGIN
from .test_answers_name_the_project_only import _caller

pytestmark = pytest.mark.django_db

OURS = {"fault": "server", "charged": False, "message": _faults.MESSAGE}


def _view(problem: ApiProblem):
    def view(_request):
        response = HttpResponse(
            json.dumps(problem.body("r1")),
            status=problem.status,
            content_type="application/problem+json",
        )
        for name, value in problem.headers.items():
            response[name] = value
        return response

    return _faults.told(view)


def _ask(view):
    return view(RequestFactory().get("/api/v1/x/y"))


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_a_fault_of_ours_says_so_and_costs_nothing(status):
    # Arrange
    view = _view(ApiProblem(status, "x.off", "the service is off", retryable=True))
    # Act
    body = json.loads(_ask(view).content)
    # Assert
    assert {k: body.get(k) for k in (*OURS, "retryable", "code", "detail")} == {
        **OURS,
        "retryable": True,
        "code": "x.off",
        "detail": "the service is off",
    }


def test_a_mistake_of_the_caller_is_not_called_ours():
    # Arrange
    view = _view(ApiProblem(400, "api.invalid_parameter", "q must not be blank"))
    # Act
    body = json.loads(_ask(view).content)
    # Assert
    assert (body["fault"], body["retryable"], body["charged"], "message" in body) == (
        "caller",
        False,
        False,
        False,
    )


def test_a_refused_call_that_cost_something_says_how_much(django_user_model):
    # Arrange
    from apps.infra.spend_app.credits import ledger, meter

    user = django_user_model.objects.create_user("pays-for-seconds")
    ledger.grant(user, 1, idempotency_key="pays-for-seconds")
    meter.record_event(
        {
            "request_id": "r1",
            "operation_id": "stats.tests.run",
            "status": 422,
            "payer": "caller",
            "user_id": user.pk,
            "cpu_seconds": 3600,
        }
    )
    view = _view(ApiProblem(422, "stats.bad_data", "the groups are too small"))
    # Act
    body = json.loads(_ask(view).content)
    # Assert
    assert (body["fault"], body["charged"], body["charged_usd"]) == (
        "caller",
        True,
        "0.05",
    )


@pytest.mark.parametrize(
    "status, code, kept",
    [
        (503, "writer.compile_unavailable", False),  # a guess
        (429, "host.free_budget_exhausted", True),  # the first of the month
        (429, "api.rate_limited", True),  # the limiter's own window
    ],
)
def test_a_waiting_time_is_told_only_when_it_is_known(status, code, kept):
    # Arrange
    view = _view(ApiProblem(status, code, "wait", headers={"Retry-After": "60"}))
    # Act
    response = _ask(view)
    # Assert
    assert response.has_header("Retry-After") is kept


def test_an_exception_nobody_answered_is_a_problem_too():
    # Arrange
    def view(_request):
        raise OSError("No space left on device: '/srv/data'")

    # Act
    response = _ask(_faults.told(view))
    body = json.loads(response.content)
    # Assert
    assert (response.status_code, body["fault"], "/srv" in str(body)) == (
        500,
        "server",
        False,
    )


def test_the_error_inside_a_finished_job_says_it_as_well():
    # Arrange
    error = {"code": "compute.node_lost", "status": 500, "detail": "x"}
    # Act
    body = _faults.finished({"data": {"id": "1", "state": "failed", "error": error}})
    # Assert
    assert {k: body["data"]["error"][k] for k in OURS} == OURS


def test_an_mcp_tool_answers_the_same_fields():
    # Arrange
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "clew_claims_validate", "arguments": {"crash": True}},
    }
    request = McpHttpRequest(
        method="POST",
        headers={"authorization": "Bearer x"},
        body=json.dumps(message).encode(),
        native=RequestFactory().post("/api/v1/mcp"),
        origin="http://testserver",
    )
    # Act
    answer = HubMcp([PLUGIN]).handle(request, McpHooks(authenticate=_caller))
    result = answer.json()["result"]
    told = json.loads(result["content"][0]["text"])
    # Assert
    assert (
        result["isError"],
        {k: result["structuredContent"][k] for k in OURS},
        told == result["structuredContent"],
    ) == (True, OURS, True)


@pytest.mark.parametrize("path", ["/api/v1/hub/projects", "/api/v1/no/such"])
def test_every_mounted_address_answers_in_this_form(path):
    # Arrange
    client = Client()
    # Act
    body = client.get(path).json()
    # Assert
    assert body["fault"] == "caller"


@pytest.mark.parametrize("path", ["/llms.txt", "/docs/web-api/"])
def test_the_documents_say_what_the_fields_mean(path):
    # Arrange
    client = Client()
    # Act
    text = client.get(path).content.decode()
    # Assert
    assert [
        w for w in ("fault", "charged", "retryable", "isError") if w not in text
    ] == []
