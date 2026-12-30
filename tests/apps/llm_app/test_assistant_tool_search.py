"""A large AI gets the same few tools every time, and finds the others.

Real pieces: the chat's own address, a local OpenAI-compatible server in place of
the provider, a real ``scitex.apis`` plugin (assistant_test_api.py) whose
operations write and delete a file in the person's project.
"""

import dataclasses
import json

import pytest
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.llm_app.assistant import tool_search
from apps.infra.llm_app.assistant.actions import ActionContext, ActionResult
from apps.infra.llm_app.assistant.destinations import _entry
from apps.infra.llm_app.assistant.finish_gate import FinishGate
from apps.infra.llm_app.assistant.small_tools import kept_back, request, tools
from apps.infra.llm_app.models import AssistantStep
from tests.apps.llm_app.test_assistant_app_operations import _user_project
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)

pytestmark = pytest.mark.django_db(transaction=True)

MAKE, DELETE = "assistant_demo_figures_generate", "assistant_demo_figures_delete"
PAGE, OTHER_PAGE = "/apps/my-projects/", "/apps/files/"


def _call(name: str, arguments: dict) -> dict:
    function = {"name": name, "arguments": json.dumps(arguments)}
    return {
        "content": None,
        "tool_calls": [{"id": "c1", "type": "function", "function": function}],
    }


class Person:
    """A signed-in person with one project, whose chat runs on a large AI."""

    def __init__(self, base, name="searcher", *, context_tokens=131072):
        self.user, self.project, self.root = _user_project(base, name, "lab")
        self.client = Client()
        self.client.force_login(self.user)
        self.size = {"context_tokens": context_tokens} if context_tokens else {}

    def ask(self, replies, text="hello", page=PAGE, **body) -> list[dict]:
        """The provider's requests for one message; ``self.events``: the stream."""
        with _Provider(replies) as provider:
            raw = {
                "label": "Large",
                "provider": "P",
                "model": "m",
                "api_base": provider.base,
                "tools": True,
                "clearance": "confidential",
                **self.size,
            }
            with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=[raw]):
                response = self.client.post(
                    reverse("llm_app:api_chat_stream"),
                    {
                        "prompt": text,
                        "destination_id": _entry(raw).id,
                        "context": {
                            "ctx_path": page,
                            "project_slug": f"{self.user.username}/lab",
                        },
                        **body,
                    },
                    content_type="application/json",
                )
                self.events = _stream(response)
        return [row["body"] for row in provider.requests]


def _names(body: dict) -> list[str]:
    return [tool["function"]["name"] for tool in body.get("tools") or []]


def _last_result(body: dict) -> dict:
    said = [m["content"] for m in body["messages"] if m["role"] == "tool"]
    return json.loads(said[-1])


@pytest.fixture
def person(demo_app):
    with override_settings(
        SCITEX_HUB_ASSISTANT_APP_TOOLS={"*": ["assistant-demo.*"]},
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(),
        SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=False,
    ):
        yield Person(demo_app)


def test_the_first_part_of_a_request_does_not_change(person):
    # Arrange
    first = person.ask([{"content": "ok"}], "draw a figure")[0]
    # Act
    second = person.ask([{"content": "ok"}], "文献を探して", page=OTHER_PAGE)[0]
    # Assert
    assert json.dumps(first["tools"]) == json.dumps(second["tools"])


def test_the_few_tools_in_their_order(person):
    # Arrange
    text = "hello"
    # Act
    names = _names(person.ask([{"content": "ok"}], text)[0])
    # Assert
    assert names == [
        "shown_names",
        "compare_table",
        "paper_results",
        "paper_undo",
        "paper_front",
        "paper_pdf",
        "about_result",
        "number_origin",
        *tool_search.AT_HAND,
        "skill_read",
        "find_tools",
        "use_tool",
    ]


def test_a_search_answers_with_the_whole_description(person):
    # Arrange
    replies = [_call("find_tools", {"want": "make a figure from my data"})]
    # Act
    bodies = person.ask(replies)
    found = _last_result(bodies[1])["tools"]
    # Assert
    assert [t["arguments"]["required"] for t in found if t["name"] == MAKE] == [
        ["title"]
    ]


def test_a_found_tool_runs_as_itself(person):
    # Arrange
    arguments = {"name": MAKE, "arguments": {"title": "Reaction time"}}
    # Act
    person.ask([_call("use_tool", arguments)])
    step = AssistantStep.objects.get(user=person.user, kind="action")
    # Assert
    assert (step.name, step.status, step.arguments) == (
        MAKE,
        "ok",
        {"title": "Reaction time"},
    )


def test_a_tool_that_deletes_waits_for_the_person(person):
    # Arrange
    arguments = {"name": DELETE, "arguments": {"figure_id": "fig-1"}}
    # Act
    person.ask([_call("use_tool", arguments)])
    # Assert
    assert [e["type"] for e in person.events if e["type"] == "confirm"] == ["confirm"]


def test_a_confirmed_tool_leaves_the_first_part_as_it_was(person):
    # Arrange
    (person.root / "figures").mkdir()
    (person.root / "figures/fig-1.txt").write_text("x")
    arguments = {"name": DELETE, "arguments": {"figure_id": "fig-1"}}
    before = person.ask([_call("use_tool", arguments)])[0]
    token = next(e["token"] for e in person.events if e["type"] == "confirm")
    # Act
    after = person.ask([{"content": "ok"}], "yes", confirm_token=token)[0]
    ran = next(m for m in after["messages"] if m.get("tool_calls"))
    # Assert
    assert (
        (person.root / "figures/fig-1.txt").exists(),
        after["tools"] == before["tools"],
        ran["tool_calls"][0]["function"]["name"],
    ) == (False, True, "use_tool")


def test_a_missing_argument_is_named_and_nothing_runs(person):
    # Arrange
    replies = [_call("use_tool", {"name": MAKE, "arguments": {}})]
    # Act
    bodies = person.ask(replies)
    # Assert
    assert "title" in _last_result(bodies[1])["error"]


def test_who_may_only_look_neither_finds_nor_runs_a_tool_of_the_project(person):
    # Arrange
    other = Person.__new__(Person)
    other.user, _own, _root = _user_project(person.root.parents[4], "looker", "own")
    other.client, other.size = Client(), person.size
    other.client.force_login(other.user)
    person.project.visibility = "public"
    person.project.save()
    context = {"ctx_path": PAGE, "project_slug": f"{person.user.username}/lab"}
    replies = [
        _call("find_tools", {"want": "make a figure"}),
        _call("use_tool", {"name": MAKE, "arguments": {"title": "x"}}),
    ]
    # Act
    bodies = other.ask(replies, context=context)
    found = json.dumps(bodies[1]["messages"][-2:])
    # Assert
    assert (MAKE in found, _last_result(bodies[2])["ok"]) == (False, False)


def test_an_ai_of_unknown_size_keeps_the_tools_that_fit_the_message(person):
    # Arrange
    person.size = {}
    # Act
    names = _names(person.ask([{"content": "ok"}], "draw a figure")[0])
    # Assert
    assert (MAKE in names, "find_tools" in names) == (True, False)


@override_settings(SCITEX_HUB_ASSISTANT_FIND_TOOLS=False)
def test_the_search_can_be_switched_off(person):
    # Arrange
    text = "draw a figure"
    # Act
    names = _names(person.ask([{"content": "ok"}], text)[0])
    # Assert
    assert (MAKE in names, "find_tools" in names) == (True, False)


def test_a_page_with_its_own_steps_keeps_them_as_tools(demo_app):
    # Arrange
    person = Person(demo_app, "own-steps")
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=False):
        names = _names(person.ask([{"content": "ok"}], page="/apps/assistant-demo/")[0])
    # Assert
    assert (names[-2:], "compare_table" in names) == ([MAKE, DELETE], False)


def test_the_system_text_says_what_else_there_is(person):
    # Arrange
    text = "hello"
    # Act
    system = person.ask([{"content": "ok"}], text)[0]["messages"][0]["content"]
    # Assert
    assert "more tools, about: project" in system


def test_searches_have_their_own_limit(person):
    # Arrange
    many = tool_search.MAX_SEARCHES + 1
    replies = [_call("find_tools", {"want": "a figure"}) for _ in range(many)]
    # Act
    bodies = person.ask(replies)
    # Assert
    assert _last_result(bodies[many])["refused"] == "tool_search_limit"


def test_a_search_is_no_reason_to_say_that_something_was_done():
    # Arrange
    find = tool_search._searching([], "en")[0]
    gate = FinishGate([{"role": "user", "content": "make a figure"}], [find])
    # Act
    gate.saw(find, ActionResult({"ok": True, "tools": []}), "ok")
    # Assert
    assert gate.called is False


@pytest.mark.parametrize(
    "arguments, name",
    [
        ('{"name": "a", "arguments": {"b": 1}}', "a"),
        ('{"name": "a"}', "a"),
        ('{"arguments": {}}', "use_tool"),
        ('{"name": "a", "argu', "use_tool"),
        ('{"name": "use_tool", "arguments": {}}', "use_tool"),
    ],
)
def test_the_call_of_the_real_tool(arguments, name):
    # Arrange
    call = {"id": "c", "function": {"name": "use_tool", "arguments": arguments}}
    # Act
    real = tool_search.meant(call)
    # Assert
    assert real["function"]["name"] == name


def _said(alone: bool) -> ActionResult:
    ctx = ActionContext(request=None, user=None, asked=request.SmallTurn())
    return tools._said(ctx, request.ORIGIN, "It is 12.", {"ok": True}, alone=alone)


def test_a_large_ai_reads_the_answer_of_a_whole_step():
    # Arrange
    alone = False
    # Act
    result = _said(alone)
    # Assert
    assert (result.data, result.for_user) == ({"ok": True, "answer": "It is 12."}, "")


def test_an_answer_the_ai_may_not_receive_goes_to_the_person_alone():
    # Arrange
    alone = True
    # Act
    result = _said(alone)
    # Assert
    assert (result.data, result.for_user) == (
        {"ok": True, "note": kept_back.NOTE},
        kept_back.signed("It is 12."),
    )


def test_the_offer_leaves_no_usable_tool_out(person):
    # Arrange
    from apps.infra.llm_app.assistant.actions import toolset_for

    ctx = ActionContext(
        request=None, user=person.user, project=person.project, page=PAGE
    )
    usable = {action.name for action in toolset_for(ctx)[0]}
    # Act
    offer = tool_search.offer(ctx, toolset_for(ctx)[0], "en")
    reached = {action.name for action in [*offer.sent, *offer.found]}
    # Assert
    assert (usable - reached, dataclasses.is_dataclass(offer)) == (set(), True)


# EOF
