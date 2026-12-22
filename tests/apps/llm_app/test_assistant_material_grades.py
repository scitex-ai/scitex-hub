"""The pane refuses an app operation that names a material graded above the turn's AI.

Real pieces, as in test_assistant_app_operations.py: a real plugin under a
temporary distribution's entry point, real users and project folders with a
real ``.scitex/grades.yaml``, the Hub's URLconf through Django's test client,
and a local OpenAI-compatible HTTP server standing in for the AI provider.
The demo plugin's ``generate`` writes its ``title`` argument into
``figures/fig-1.txt``; the model names a project file in that argument.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings

from apps.infra.llm_app.assistant import destinations
from apps.infra.project_app.models import Project
from tests.apps.llm_app.test_assistant_app_operations import GENERATE, _call, _send
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _Provider

SECRET = "sources/interview.txt"
GRADES = f"grades:\n  - path: {SECRET}\n    grade: confidential\n"


def _graded_project(base, username):
    user = User.objects.create_user(username)
    Project.objects.create(name="survey", slug="survey", owner=user)
    root = base / "data" / "users" / username / "proj" / "survey"
    (root / "sources").mkdir(parents=True)
    (root / SECRET).write_text("what was said")
    (root / ".scitex").mkdir()
    (root / ".scitex" / "grades.yaml").write_text(GRADES)
    return user, root


def _turn(default_destination, username, root_user):
    """One turn in which the model names the confidential file; the tool's reply."""
    user, _root = root_user
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": SECRET})]},
        {"content": "Done."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        _send(client, "make a figure of the interview", f"{username}/survey")
    tool_messages = [
        m for m in provider.requests[1]["body"]["messages"] if m["role"] == "tool"
    ]
    return json.loads(tool_messages[-1]["content"])


@pytest.mark.django_db(transaction=True)
def test_an_internal_ai_is_refused_a_confidential_material(demo_app, default_destination):
    # Arrange: the default destination's clearance is internal.
    project = _graded_project(demo_app, "gr-refused")

    # Act
    reply = _turn(default_destination, "gr-refused", project)

    # Assert
    assert (reply["ok"], reply["grade"], reply["clearance"]) == (
        False,
        "confidential",
        "internal",
    )


@pytest.mark.django_db(transaction=True)
def test_a_refused_operation_does_not_run(demo_app, default_destination):
    # Arrange
    project = _graded_project(demo_app, "gr-norun")

    # Act
    _turn(default_destination, "gr-norun", project)

    # Assert
    assert not (project[1] / "figures" / "fig-1.txt").exists()


@pytest.mark.django_db(transaction=True)
def test_an_ai_cleared_for_confidential_runs_it(demo_app, default_destination):
    # Arrange
    project = _graded_project(demo_app, "gr-cleared")
    with override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE="confidential"):
        # Act
        _turn(default_destination, "gr-cleared", project)

    # Assert
    assert (project[1] / "figures" / "fig-1.txt").read_text() == SECRET


@pytest.mark.django_db(transaction=True)
def test_a_text_naming_no_project_file_is_not_checked(demo_app, default_destination):
    # Arrange: an ordinary title, under a public-only destination.
    user, root = _graded_project(demo_app, "gr-plain")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Done."},
    ]
    with (
        override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE="public"),
        _Provider(replies) as provider,
    ):
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        _send(client, "plot CPI", "gr-plain/survey")

    # Assert
    assert (root / "figures" / "fig-1.txt").read_text() == "CPI"


def _extras(*clearances):
    return json.dumps(
        [
            {
                "label": f"E{n}",
                "provider": "P",
                "model": f"m{n}",
                "api_base": f"http://127.0.0.1:{8000 + n}/v1",
                **({"clearance": c} if c is not None else {}),
            }
            for n, c in enumerate(clearances)
        ]
    )


def test_a_grade_that_does_not_exist_closes_the_list(default_destination):
    # Arrange
    default_destination("http://127.0.0.1:9/v1")
    extras = _extras(None, "top-secret")

    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=extras):
        listed = destinations.catalog()

    # Assert
    assert listed == []


def test_each_destination_has_its_clearance(
    default_destination,
):
    # Arrange: unset (internal) and confidential.
    default_destination("http://127.0.0.1:9/v1")
    extras = _extras(None, "confidential")

    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=extras):
        listed = destinations.catalog()

    # Assert
    assert [(e.label, e.clearance) for e in listed] == [
        ("Default · default-model", "internal"),
        ("E0", "internal"),
        ("E1", "confidential"),
    ]


def test_the_pane_is_shown_the_destinations_clearance(default_destination):
    # Arrange
    default_destination("http://127.0.0.1:9/v1")
    with override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE="public"):
        (entry,) = destinations.catalog()

        # Act
        shown = entry.as_dict()

    # Assert
    assert shown["clearance"] == "public"


def test_an_invalid_default_clearance_is_the_strictest(default_destination):
    # Arrange
    default_destination("http://127.0.0.1:9/v1")

    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE="everything"):
        (entry,) = destinations.catalog()

    # Assert
    assert entry.clearance == "public"
