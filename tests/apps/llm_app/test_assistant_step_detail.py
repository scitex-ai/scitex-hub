"""A step keeps its result or error: on its log row, its tag, its saved message.

Run12 on dev (2026-12-22): four ``figrecipe_plt_line`` calls showed only
"failed 34.4 s" in the pane; ``AssistantStep`` kept no result, so nobody
could say why they failed, and after a reload the tags were gone.

Real pieces: real users and projects, the pane's real container tools, step
runner and turn loop, a local OpenAI-compatible provider, the real sessions
API views.
"""

import json

import pytest
from apps.infra.llm_app.assistant.actions import ActionResult

from apps.infra.llm_app.assistant.destinations import configured_default
from apps.infra.llm_app.assistant.step_records import (
    STEP_DETAIL_CHARS,
    clean_tool_steps,
    step_detail,
)
from apps.infra.llm_app.models import AssistantStep, ChatMessage, ChatSession
from apps.infra.llm_app.views.sessions import (
    api_session_add_message,
    api_shared_session,
)
from tests.apps.llm_app.scitex_way_workspace import (
    FIGURE,
    WorkspaceRunner,
    call,
    pane_turn,
    project_context,
    workspace_actions,
)
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike

ERROR = "FileNotFoundError: [Errno 2] No such file or directory: 'figures/a.png'"
FIGURE_CALL = {"spec": {"plots": []}, "output_path": "figures/a.png"}


def _failed_turn(default_destination):
    ctx, _root = project_context()
    actions = workspace_actions(ctx, WorkspaceRunner(error=ERROR))
    replies = [
        {"content": None, "tool_calls": [call("c1", FIGURE, FIGURE_CALL)]},
        {"content": "It failed."},
    ]
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        events = pane_turn(configured_default(), ctx, actions, "Hello.")
    return events, ctx


def _ended(events) -> dict:
    return next(e for e in events if e["type"] == "tool_end")


class _Read:
    name, operation = "hub_files_get", ""


# --- what a step keeps ---------------------------------------------------------


def test_a_failed_steps_detail_says_why():
    # Arrange
    result = ActionResult({"ok": False, "error": ERROR})
    # Act
    detail = step_detail(None, result, "failed")
    # Assert
    assert "No such file or directory: 'figures/a.png'" in detail


def test_a_secret_in_a_result_is_masked():
    # Arrange
    result = ActionResult({"ok": False, "error": "key sk-abcdefghijklmnopqrstuv"})
    # Act
    detail = step_detail(None, result, "failed")
    # Assert
    assert "sk-abcdefghijklmnopqrstuv" not in detail


def test_a_long_result_is_cut_to_the_limit():
    # Arrange
    result = ActionResult({"ok": True, "result": "x" * 10_000})
    # Act
    detail = step_detail(None, result, "ok")
    # Assert
    assert len(detail) <= STEP_DETAIL_CHARS


def test_a_reads_contents_are_not_kept():
    # Arrange
    result = ActionResult({"ok": True, "content": "the file's text"})
    # Act
    detail = step_detail(_Read(), result, "ok")
    # Assert
    assert detail == ""


@pytest.mark.django_db(transaction=True)
def test_the_log_row_keeps_the_error(way_pane, default_destination):
    # Arrange
    _events, ctx = _failed_turn(default_destination)
    # Act
    row = AssistantStep.objects.get(user=ctx.user, kind="action", name=FIGURE)
    # Assert
    assert ERROR.split(": ", 1)[1] in row.result_text


@pytest.mark.django_db(transaction=True)
def test_the_tag_gets_the_error(way_pane, default_destination):
    # Arrange
    events, _ctx = _failed_turn(default_destination)
    # Act
    ended = _ended(events)
    # Assert
    assert ERROR.split(": ", 1)[1] in ended["detail"]


# --- the saved message's tags ----------------------------------------------------


def test_a_saved_steps_fields_are_bounded():
    # Arrange
    steps = [{"name": "t", "status": "failed", "detail": "y" * 9_000, "x": 1}]
    # Act
    cleaned = clean_tool_steps(steps)
    # Assert
    assert cleaned == [{"name": "t", "status": "failed", "detail": "y" * 2_000}]


def test_names_saved_before_are_kept():
    # Arrange
    steps = ["seri_facts_lookup", 3, {"status": "ok"}]
    # Act
    cleaned = clean_tool_steps(steps)
    # Assert
    assert cleaned == ["seri_facts_lookup"]


def _save(rf, user, session, steps):
    request = rf.post(
        "/",
        data={"role": "assistant", "text": "Answer", "tools_used": steps},
        content_type="application/json",
    )
    request.user = user
    return api_session_add_message(request, session.pk)


@pytest.mark.django_db
def test_the_steps_are_saved_with_the_message(rf, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(username="step-saver")
    session = ChatSession.objects.create(user=user, title="Pane")
    steps = [
        {"name": FIGURE, "status": "failed", "duration_ms": 34_400, "detail": ERROR}
    ]
    # Act
    _save(rf, user, session, steps)
    # Assert
    assert ChatMessage.objects.get(session=session).tools_used == steps


@pytest.mark.django_db
def test_a_shared_conversation_shows_no_step_detail(rf, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(username="step-sharer")
    session = ChatSession.objects.create(user=user, title="Pane", is_shared=True)
    _save(rf, user, session, [{"name": FIGURE, "status": "failed", "detail": ERROR}])
    # Act
    shared = json.loads(api_shared_session(rf.get("/"), session.share_token).content)
    # Assert
    assert shared["messages"][0]["tools_used"] == [FIGURE]
