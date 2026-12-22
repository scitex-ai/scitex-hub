"""A step says what it is doing while it runs, and the pane shows it at once.

Real pieces only: an action that reports and sleeps, the Hub's chat endpoint
through Django's test client, a real operation view, and a local
OpenAI-compatible server standing in for the AI provider.
"""

import dataclasses
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.http import JsonResponse
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse

from apps.infra.llm_app.assistant.actions import ActionContext
from apps.infra.llm_app.assistant.app_operations import run_operation
from apps.infra.llm_app.assistant.step_progress import MAX_SUBSTEPS, StepProgress
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)

REPORTING = ("tests.apps.llm_app.assistant_reporting_test_actions",)


def _labels(progress) -> list:
    return [(s["label"], s["status"]) for s in progress.steps()]


def test_a_new_label_ends_the_one_before():
    # Arrange
    progress = StepProgress()
    # Act
    progress.report("Read")
    progress.report("Draw")
    # Assert
    assert _labels(progress) == [("Read", "ok"), ("Draw", "running")]


@pytest.mark.parametrize("label", ["", None, "   ", "Read"])
def test_nothing_new_changes_nothing(label):
    # Arrange
    progress = StepProgress()
    progress.report("Read")
    # Act
    progress.report(label)
    # Assert
    assert _labels(progress) == [("Read", "running")]


def test_a_step_that_reports_without_end_is_held():
    # Arrange
    progress = StepProgress()
    # Act
    for number in range(MAX_SUBSTEPS * 3):
        progress.report(f"Part {number}")
    # Assert
    assert len(progress.steps()) == MAX_SUBSTEPS


def test_an_operation_finds_the_reporter_on_its_request():
    # Arrange
    progress = StepProgress()

    def view(request):
        request.scitex_report_step("Read the tables")
        return JsonResponse({"data": {}})

    op = SimpleNamespace(
        package="hub",
        operation_id="hub.things.list",
        project_scoped=False,
        id_param=None,
        url="/api/v1/hub/things",
        method="GET",
        access="read",
        verb="list",
    )
    ctx = ActionContext(request=RequestFactory().get("/"), user=None)
    # Act
    run_operation(op, view, dataclasses.replace(ctx, report_step=progress.report), {})
    # Assert
    assert _labels(progress) == [("Read the tables", "running")]


@pytest.fixture
def events(db, default_destination):
    """The stream of a turn whose model calls the reporting action once."""
    call = {
        "id": "c1",
        "type": "function",
        "function": {"name": "test_reporting", "arguments": "{}"},
    }
    replies = [{"content": None, "tool_calls": [call]}, {"content": "Noted."}]
    with (
        override_settings(
            SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
            SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
            SCITEX_HUB_ASSISTANT_ACTION_MODULES=REPORTING,
        ),
        _Provider(replies) as provider,
    ):
        default_destination(provider.base)
        client = Client()
        client.force_login(User.objects.create_user("live-steps"))
        current = client.get(reverse("llm_app:api_current_model")).json()
        yield _stream(
            client.post(
                reverse("llm_app:api_chat_stream"),
                {"prompt": "run it", "destination_id": current["destination"]["id"]},
                content_type="application/json",
            )
        )


@pytest.mark.django_db(transaction=True)
def test_the_pane_hears_of_each_part_before_the_step_ends(events):
    # Arrange
    kinds = [e["type"] for e in events]
    # Act
    shown = [e["steps"][-1]["label"] for e in events if e["type"] == "tool_progress"]
    # Assert
    assert (shown, kinds.index("tool_progress") < kinds.index("tool_end")) == (
        ["Read the tables", "Draw the charts"],
        True,
    )
