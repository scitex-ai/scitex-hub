"""A step that breaks off says what kind of error it was, and never what is secret."""

from types import SimpleNamespace

from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory

from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    AssistantAction,
    run_action,
)
from apps.infra.llm_app.assistant.app_operations import run_operation

OPERATION = SimpleNamespace(
    package="hub",
    operation_id="hub.things.list",
    project_scoped=False,
    id_param=None,
    url="/api/v1/hub/things",
    method="GET",
    access="read",
    verb="list",
)


def _context():
    return ActionContext(request=RequestFactory().get("/"), user=None)


def _error_of_a_crash():
    def crash(ctx, arguments):
        raise ConnectionError("postgres://name:key@host/db")

    action = AssistantAction("x", "hub", "X", "x", crash, needs_project=False)
    return run_action(action, _context(), {}).data["error"]


def _error_of(response):
    return run_operation(OPERATION, lambda request: response, _context(), {}).data[
        "error"
    ]


def test_a_crash_names_the_kind_of_error():
    # Arrange
    # Act
    error = _error_of_a_crash()
    # Assert
    assert "ConnectionError" in error


def test_a_crash_does_not_quote_the_message():
    # Arrange
    # Act
    error = _error_of_a_crash()
    # Assert
    assert "postgres" not in error


def test_an_app_that_breaks_off_without_a_reason_may_have_done_part():
    # Arrange
    # Act
    error = _error_of(HttpResponse("<h1>Server Error</h1>", status=500))
    # Assert
    assert "500" in error and "Part of it may have been done" in error


def test_the_reason_an_app_gives_is_passed_on_with_whose_fault_it_was():
    # Arrange
    # Act
    error = _error_of(JsonResponse({"detail": "The publisher is slow."}, status=503))
    # Assert
    assert error == (
        "This was not done because of a fault on our side. Nothing was charged. "
        "The publisher is slow."
    )


def test_a_refusal_without_a_reason_keeps_its_title():
    # Arrange
    # Act
    error = _error_of(JsonResponse({"title": "Not found"}, status=404))
    # Assert
    assert error == "Not found"
