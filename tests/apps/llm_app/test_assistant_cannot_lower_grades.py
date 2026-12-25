"""The pane's AI can never lower a material's grade, only the user can.

Otherwise it could lower a grade first and read the material after: by
moving the grades file away, or by moving a confidential file into a folder
graded public. Real pieces as in test_assistant_material_grades.py: the Hub's
URLconf, real project folders with a real ``.scitex/grades.yaml``, and a local
OpenAI-compatible server for the AI. The model calls the Hub's own file
operations (``hub_files_*``), which the pane offers on every page.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.project_app.models import Project
from tests.apps.llm_app.test_assistant_app_operations import _call, _send
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _Provider

GRADES = (
    "grades:\n"
    "  - path: sources/\n    grade: confidential\n"
    "  - path: public/\n    grade: public\n"
)


def _project(base, username):
    user = User.objects.create_user(username)
    Project.objects.create(name="survey", slug="survey", owner=user)
    root = base / "data" / "users" / username / "proj" / "survey"
    (root / "sources").mkdir(parents=True)
    (root / "public").mkdir()
    (root / "sources" / "interview.txt").write_text("what was said")
    (root / ".scitex").mkdir()
    (root / ".scitex" / "grades.yaml").write_text(GRADES)
    return user, root


def _ask(default_destination, user, username, tool, arguments):
    """One turn in which the model calls *tool*; the tool's reply to the model."""
    replies = [
        {"content": None, "tool_calls": [_call("c1", tool, arguments)]},
        {"content": "Done."},
    ]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        _send(client, "tidy the project", f"{username}/survey")
    tool_messages = [
        m for m in provider.requests[1]["body"]["messages"] if m["role"] == "tool"
    ]
    return json.loads(tool_messages[-1]["content"])


MOVE_OUT = {"file_id": "sources~interview.txt", "to_path": "public/interview.txt"}


@pytest.mark.django_db(transaction=True)
def test_moving_a_confidential_file_into_a_public_folder_is_refused(
    demo_app, default_destination
):
    # Arrange
    user, _root = _project(demo_app, "lg-move")

    # Act
    reply = _ask(default_destination, user, "lg-move", "hub_files_move", MOVE_OUT)

    # Assert
    assert (reply["ok"], reply["grade"]) == (False, "confidential")


@pytest.mark.django_db(transaction=True)
def test_a_refused_move_leaves_the_file_where_it_was(demo_app, default_destination):
    # Arrange
    user, root = _project(demo_app, "lg-stay")

    # Act
    _ask(default_destination, user, "lg-stay", "hub_files_move", MOVE_OUT)

    # Assert
    assert (
        (root / "sources" / "interview.txt").exists(),
        (root / "public" / "interview.txt").exists(),
    ) == (True, False)


@pytest.mark.django_db(transaction=True)
def test_copying_a_confidential_folder_into_a_public_one_is_refused(
    demo_app, default_destination
):
    # Arrange
    user, root = _project(demo_app, "lg-copy")
    arguments = {"file_id": "sources", "to_path": "public/sources"}

    # Act
    _ask(default_destination, user, "lg-copy", "hub_files_copy", arguments)

    # Assert
    assert not (root / "public" / "sources").exists()


@pytest.mark.django_db(transaction=True)
def test_moving_the_grades_file_away_is_refused(demo_app, default_destination):
    # Arrange
    user, root = _project(demo_app, "lg-file")
    arguments = {"file_id": ".scitex~grades.yaml", "to_path": "old-grades.yaml"}

    # Act
    _ask(default_destination, user, "lg-file", "hub_files_move", arguments)

    # Assert
    assert (root / ".scitex" / "grades.yaml").read_text() == GRADES


@pytest.mark.django_db(transaction=True)
def test_moving_the_scitex_folder_away_is_refused(demo_app, default_destination):
    # Arrange
    user, root = _project(demo_app, "lg-dir")
    arguments = {"file_id": ".scitex", "to_path": "old-scitex"}

    # Act
    _ask(default_destination, user, "lg-dir", "hub_files_move", arguments)

    # Assert
    assert (root / ".scitex" / "grades.yaml").exists()


@pytest.mark.django_db(transaction=True)
def test_the_ai_may_still_raise_a_grade_when_it_creates_the_grades_file(
    demo_app, default_destination
):
    # Arrange: no grades file yet; the new one only raises.
    user, root = _project(demo_app, "lg-raise")
    (root / ".scitex" / "grades.yaml").unlink()
    raised = "grades:\n  - path: sources/\n    grade: confidential\n"
    arguments = {"path": ".scitex/grades.yaml", "content": raised}

    # Act
    _ask(default_destination, user, "lg-raise", "hub_files_create", arguments)

    # Assert
    assert (root / ".scitex" / "grades.yaml").read_text() == raised


@pytest.mark.django_db(transaction=True)
def test_a_new_grades_file_that_lowers_a_grade_is_refused(
    demo_app, default_destination
):
    # Arrange: no grades file yet (everything internal); the new one says public.
    user, root = _project(demo_app, "lg-lower")
    (root / ".scitex" / "grades.yaml").unlink()
    lowered = 'grades:\n  - path: "*"\n    grade: public\n'
    arguments = {"path": ".scitex/grades.yaml", "content": lowered}

    # Act
    _ask(default_destination, user, "lg-lower", "hub_files_create", arguments)

    # Assert
    assert not (root / ".scitex" / "grades.yaml").exists()


@pytest.mark.django_db(transaction=True)
def test_moving_within_the_same_grade_still_runs(demo_app, default_destination):
    # Arrange
    user, root = _project(demo_app, "lg-same")
    arguments = {"file_id": "sources~interview.txt", "to_path": "sources/old.txt"}

    # Act
    _ask(default_destination, user, "lg-same", "hub_files_move", arguments)

    # Assert
    assert (root / "sources" / "old.txt").read_text() == "what was said"


@pytest.mark.django_db(transaction=True)
def test_raising_a_files_grade_waits_for_the_users_confirm(
    demo_app, default_destination
):
    # Arrange: public/ is public; the model grades a file in it confidential.
    user, root = _project(demo_app, "lg-up")
    (root / "public" / "plan.md").write_text("plan")
    arguments = {"file_id": "public~plan.md", "grade": "confidential"}

    # Act
    reply = _ask(default_destination, user, "lg-up", "hub_files_grade", arguments)

    # Assert
    assert (
        reply.get("needs_confirmation"),
        (root / ".scitex" / "grades.yaml").read_text(),
    ) == (True, GRADES)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("visibility, made", [("public", False), ("private", True)])
def test_only_a_public_project_waits_for_the_users_confirm(
    demo_app, default_destination, visibility, made
):
    # Arrange
    user, _root = _project(demo_app, "lg-new")
    arguments = {"name": "open-data", "visibility": visibility, "template": "blank"}

    # Act
    reply = _ask(default_destination, user, "lg-new", "hub_projects_create", arguments)

    # Assert
    assert (
        bool(reply.get("needs_confirmation")),
        Project.objects.filter(owner=user, name="open-data").exists(),
    ) == (not made, made)


@pytest.mark.django_db(transaction=True)
def test_the_ai_may_not_lower_a_folders_grade(demo_app, default_destination):
    # Arrange
    user, root = _project(demo_app, "lg-down")
    arguments = {"file_id": "sources", "grade": "public"}

    # Act
    reply = _ask(default_destination, user, "lg-down", "hub_files_grade", arguments)

    # Assert
    assert (reply["ok"], (root / ".scitex" / "grades.yaml").read_text()) == (
        False,
        GRADES,
    )
