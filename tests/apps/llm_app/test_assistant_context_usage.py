"""The pane is told how much context a turn used, and what used it.

Operator, 2026-12-22 (uid 3546): a UI that shows how much context the AI is
using and what consumes it. The server measures it where the request is
assembled (``assistant.context_usage``) and sends it as a ``context_usage``
stream event; the browser saves it with the answer, so a reload shows it.

Real pieces: real users and projects, the pane's real turn loop and views, and
local OpenAI-compatible servers that report (or do not report) usage.
"""

import json
import re

import pytest
from django.contrib.auth.models import User
from django.template.loader import render_to_string
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import translation

from apps.infra.llm_app.assistant import context_usage as cu
from apps.infra.llm_app.assistant import transport
from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction
from apps.infra.llm_app.assistant.destinations import _entry
from apps.infra.llm_app.models import ChatMessage, ChatSession
from apps.infra.llm_app.page_context import guide_prompt
from apps.infra.llm_app.views.sessions import (
    api_session_add_message,
    api_session_messages,
    api_shared_session,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    _Provider,
    _stream,
)
from tests.apps.llm_app.test_assistant_tool_turns import _GroqLike

TEST_ACTIONS = ("tests.apps.llm_app.assistant_test_actions",)
SKILL = "## App skill: demo\n\nRead 01_start.md first."
SYSTEM = f"You are an assistant.\n\n{SKILL}\n\nYour tools are below."
QUESTION = "How many rows are in data.csv?"


def _destination(**fields):
    return _entry(
        {
            "provider": "P",
            "model": "m",
            "api_base": "http://127.0.0.1:9/v1",
            "tools": True,
            **fields,
        }
    )


def _action(name: str, package: str, size: int = 400) -> AssistantAction:
    return AssistantAction(
        name=name,
        app="SciTeX",
        title=name,
        description="d" * size,
        run=lambda ctx, args: ActionResult({"ok": True}),
        package=package,
    )


ACTIONS = [
    _action("figrecipe_plot", "figrecipe", 4000),
    _action("figrecipe_crop", "figrecipe", 4000),
    _action("stats_describe", "stats", 800),
]


def _messages(system: str = SYSTEM, user=QUESTION) -> list[dict]:
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "Hello."},
        {"role": "assistant", "content": "Hello, how can I help?"},
        {"role": "user", "content": user},
    ]


def _meter(messages=None, **kwargs) -> cu.ContextMeter:
    options = {"available": 474, "skill": SKILL, **kwargs}
    entry = options.pop("entry", None) or _destination()
    return cu.ContextMeter(entry, messages or _messages(), ACTIONS, **options)


# --- the breakdown -----------------------------------------------------------


def test_the_parts_add_up_to_the_amount_used():
    # Arrange
    meter = _meter()
    # Act
    event = meter.started(_messages(), tools=True)
    # Assert
    assert sum(event["parts"].values()) == event["used"]


def test_the_skill_text_is_counted_apart_from_the_instructions():
    # Arrange
    with_skill, without = _meter(), _meter(skill="")
    # Act
    parts = [m.started(_messages(), tools=True)["parts"] for m in (with_skill, without)]
    # Assert
    assert parts[0]["instructions"] + parts[0]["skill"] == pytest.approx(
        parts[1]["instructions"], abs=2
    )


def test_a_skill_that_was_not_sent_counts_nothing():
    # Arrange
    messages = _messages(system="You are an assistant.")
    # Act
    event = _meter(messages).started(messages, tools=True)
    # Assert
    assert event["parts"]["skill"] == 0


def test_the_page_s_context_counts_with_the_message():
    # Arrange: the real page guide, for a page with many controls.
    page = {
        "ctx_path": "/apps/writer/",
        "ctx_title": "first-study · Writer",
        "page_controls": [f"Control number {i}" for i in range(20)],
    }
    guided = _messages(system=guide_prompt(page))
    plain = _messages(system="You are an assistant.")
    # Act
    sizes = [
        _meter(m).started(m, tools=True)["parts"]["message"] for m in (guided, plain)
    ]
    # Assert
    assert sizes[0] > sizes[1] + 100


def test_an_attached_image_is_not_counted_by_its_encoded_bytes():
    # Arrange
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 300_000}}  # fmt: skip
    messages = _messages(user=[{"type": "text", "text": "What is this?"}, image])
    # Act
    event = _meter(messages).started(messages, tools=True)
    # Assert
    assert (event["images"], event["parts"]["message"] < 1000) == (1, True)


def test_a_tool_call_and_its_result_count_as_tool_results():
    # Arrange
    messages = _messages()
    conversation = [
        *messages,
        {"role": "assistant", "content": None, "tool_calls": [{"id": "c1"}]},
        {"role": "tool", "tool_call_id": "c1", "content": "x" * 3000},
    ]
    # Act
    event = _meter(messages).finished(conversation, tools=True)
    # Assert
    assert 750 <= event["parts"]["tool_results"] < 800


def test_the_tools_say_how_many_were_sent_of_how_many():
    # Arrange
    meter = _meter()
    # Act
    tools = meter.started(_messages(), tools=True)["tools"]
    # Assert
    assert (tools["offered"], tools["available"]) == (3, 474)


def test_the_costliest_tool_package_comes_first():
    # Arrange
    meter = _meter()
    # Act
    groups = meter.started(_messages(), tools=True)["tools"]["groups"]
    # Assert
    assert [(g["name"], g["tools"]) for g in groups] == [("figrecipe", 2), ("stats", 1)]


def test_the_packages_past_the_first_five_are_summed():
    # Arrange
    actions = [_action(f"p{i}_run", f"p{i}", 1000 - 100 * i) for i in range(8)]
    meter = cu.ContextMeter(_destination(), _messages(), actions, available=8)
    # Act
    groups = meter.started(_messages(), tools=True)["tools"]["groups"]
    # Assert
    assert [(g["name"], g["tools"]) for g in groups[4:]] == [("p4", 1), ("", 3)]


def test_tool_definitions_are_counted_at_the_recorded_bytes_per_token():
    # Arrange: dev, 2026-12-22: 195 KB of definitions were 24230 Groq tokens.
    recorded_bytes, recorded_tokens = 195_000, 24_230
    # Act
    estimated = recorded_bytes / cu.TOOL_BYTES_PER_TOKEN
    # Assert
    assert estimated == pytest.approx(recorded_tokens, rel=0.05)


# --- the provider's own count, and the model's window ------------------------


def test_the_provider_s_count_replaces_the_estimated_total():
    # Arrange
    meter = _meter()
    # Act
    event = meter.finished(_messages(), tools=True, usage={"prompt_tokens": 5123})
    # Assert
    assert (event["used"], event["source"], sum(event["parts"].values())) == (
        5123,
        "provider",
        5123,
    )


def test_without_a_provider_count_the_total_is_an_estimate():
    # Arrange
    meter = _meter()
    # Act
    event = meter.finished(_messages(), tools=True, usage=None)
    # Assert
    assert event["source"] == "estimate"


def test_a_known_window_is_sent():
    # Arrange
    entry = _destination(**{"context_tokens": 131072})
    # Act
    event = _meter(entry=entry).started(_messages(), tools=True)
    # Assert
    assert event["window"] == 131072


def test_a_window_that_is_only_shown_is_sent():
    # Arrange
    entry = _destination(**{"shown_context_tokens": 131072})
    meter = cu.ContextMeter(entry, _messages(), ACTIONS)
    # Act
    event = meter.started(_messages(), tools=True)
    # Assert
    assert event["window"] == 131072


def test_a_window_that_is_only_shown_is_listed():
    # Arrange
    entry = _destination(**{"shown_context_tokens": 131072})
    # Act
    listed = entry.as_dict()
    # Assert
    assert listed["context_tokens"] == 131072


@pytest.mark.parametrize("budget", ["history_budget", "result_budget", "tool_budget"])
def test_a_window_that_is_only_shown_changes_no_budget(budget):
    # Arrange
    shown = _destination(**{"shown_context_tokens": 131072})
    plain = _destination()
    # Act
    budgets = [getattr(entry, budget)() for entry in (shown, plain)]
    # Assert
    assert budgets[0] == budgets[1]


def test_an_unknown_window_is_not_invented():
    # Arrange
    entry = _destination()
    # Act
    event = _meter(entry=entry).started(_messages(), tools=True)
    # Assert
    assert "window" not in event


def test_the_listing_names_a_known_window():
    # Arrange
    entries = [_destination(**{"context_tokens": 131072}), _destination()]
    # Act
    listed = [e.as_dict().get("context_tokens") for e in entries]
    # Assert
    assert listed == [131072, None]


def test_a_fault_in_the_meter_gives_no_event_instead_of_an_error():
    # Arrange
    meter = _meter()
    unreadable = [object()]
    # Act
    event = meter.started(unreadable, tools=True)
    # Assert
    assert event is None


def test_a_fault_in_the_meter_is_logged(caplog):
    # Arrange
    meter = _meter()
    unreadable = [object()]
    # Act
    with caplog.at_level("ERROR", logger=cu.logger.name):
        meter.finished(unreadable, tools=True)
    # Assert
    assert "could not be measured" in caplog.text


def test_a_smaller_last_request_does_not_hide_the_turn_s_largest():
    # Arrange: the closing round of a turn carries no tool definitions.
    meter = _meter()
    meter.finished(_messages(), tools=True, usage={"prompt_tokens": 5000})
    # Act
    closing = meter.finished(_messages(), tools=False, usage={"prompt_tokens": 900})
    # Assert
    assert closing is None


# --- whole pane turns --------------------------------------------------------


def _pane_events(base, default_destination, username, **body) -> list[dict]:
    default_destination(base)
    client = Client()
    client.force_login(User.objects.create_user(username))
    listing = client.get(reverse("llm_app:api_current_model")).json()
    return _stream(
        client.post(
            reverse("llm_app:api_chat_stream"),
            {
                "prompt": QUESTION,
                "destination_id": listing["destination"]["id"],
                "context": {"ctx_path": "/apps/writer/", "ctx_title": "Writer"},
                **body,
            },
            content_type="application/json",
        )
    )


def _usage(events) -> list[dict]:
    return [e for e in events if e["type"] == "context_usage"]


with_tools = override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
    SCITEX_HUB_ASSISTANT_ACTION_MODULES=TEST_ACTIONS,
)


@pytest.mark.django_db(transaction=True)
@with_tools
def test_a_real_turn_counts_the_skill_text_it_sent(default_destination):
    # Arrange: the Writer page offers the skill reader, whose index is sent.
    replies = [{"content": "Three."}]
    # Act
    with _GroqLike(replies) as provider:
        events = _pane_events(provider.base, default_destination, "ctx-usage-skill")
    # Assert
    assert _usage(events)[0]["parts"]["skill"] > 0


@pytest.mark.django_db(transaction=True)
@with_tools
def test_a_turn_with_tools_ends_with_the_provider_s_count(default_destination):
    # Arrange
    replies = [{"content": "Three."}]
    # Act
    with _GroqLike(replies) as provider:
        events = _pane_events(provider.base, default_destination, "ctx-usage-tools")
    last = _usage(events)[-1]
    # Assert
    assert (last["used"], last["source"], last["tools"]["offered"] > 0) == (
        4100,
        "provider",
        True,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_a_text_only_turn_reports_an_estimate_when_no_count_comes(default_destination):
    # Arrange
    replies = [{"content": "Three."}]
    # Act
    with _Provider(replies) as provider:
        events = _pane_events(provider.base, default_destination, "ctx-usage-text")
    last = _usage(events)[-1]
    # Assert
    assert (last["source"], last["tools"]["offered"]) == ("estimate", 0)


@pytest.mark.django_db(transaction=True)
@with_tools
def test_a_refused_turn_still_says_what_was_sent(default_destination):
    # Arrange
    refused = {"status": 413, "body": {"error": {"message": "Request too large"}}}
    # Act
    with _GroqLike([refused]) as provider:
        events = _pane_events(provider.base, default_destination, "ctx-usage-refused")
    # Assert
    assert [e["type"] for e in events if e["type"] in ("context_usage", "error")] == [
        "context_usage",
        "error",
    ]


@pytest.mark.parametrize(
    "tail",
    [
        {"choices": [], "usage": {"prompt_tokens": 77}},
        {"choices": [{"delta": {}}], "x_groq": {"usage": {"prompt_tokens": 77}}},
    ],
)
def test_a_streamed_answer_s_usage_is_read(tail):
    # Arrange
    lines = [
        json.dumps({"choices": [{"delta": {"content": "hi"}}]}),
        json.dumps(tail),
        "[DONE]",
    ]
    # Act
    events = list(transport.read_events(f"data: {line}\n".encode() for line in lines))
    # Assert
    assert events == [
        {"type": "chunk", "text": "hi"},
        {"type": "usage", "usage": {"prompt_tokens": 77}},
        {"type": "done"},
    ]


# --- saved with the answer ---------------------------------------------------


def _saved(rf, user, session, usage):
    request = rf.post(
        "/",
        data={"role": "assistant", "text": "Answer", "context_usage": usage},
        content_type="application/json",
    )
    request.user = user
    return api_session_add_message(request, session.pk)


@pytest.mark.django_db
def test_the_meter_s_texts_are_all_japanese_for_a_japanese_user(compiled_catalogs):
    # Arrange
    latin = re.compile(r"[A-Za-z]{2,}")
    with translation.override("ja"):
        html = render_to_string("chat/partials/context_usage.html")
    texts = re.findall(r'(?:data-text-[a-z-]+|aria-label)="([^"]*)"', html)
    texts += re.findall(r">([^<>]*[^<>\s][^<>]*)<", html)
    # Act: placeholders, and the word AI, are the only Latin words.
    left = [t for t in texts if latin.search(re.sub(r"\{\w+\}|AI", "", t))]
    # Assert
    assert (len(texts) >= 20, left) == (True, [])


def _event() -> dict:
    return _meter().finished(_messages(), tools=True, usage={"prompt_tokens": 5123})


@pytest.mark.django_db
def test_a_saved_answer_gives_its_usage_back_on_reload(rf, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(username="usage-saver")
    session = ChatSession.objects.create(user=user, title="Pane")
    _saved(rf, user, session, _event())
    request = rf.get("/")
    request.user = user
    # Act
    listed = json.loads(api_session_messages(request, session.pk).content)
    # Assert
    expected = {k: v for k, v in _event().items() if k != "type"}
    assert listed["messages"][0]["context_usage"] == expected


@pytest.mark.django_db
def test_a_malformed_usage_is_not_saved(rf, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(username="usage-breaker")
    session = ChatSession.objects.create(user=user, title="Pane")
    # Act
    _saved(rf, user, session, {"used": "lots", "parts": {"tools": -4}, "x": "y"})
    # Assert
    assert ChatMessage.objects.get(session=session).context_usage == {}


@pytest.mark.django_db
def test_a_shared_conversation_shows_no_usage(rf, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(username="usage-sharer")
    session = ChatSession.objects.create(user=user, title="Pane", is_shared=True)
    _saved(rf, user, session, _event())
    # Act
    shared = json.loads(api_shared_session(rf.get("/"), session.share_token).content)
    # Assert
    assert "context_usage" not in shared["messages"][0]


# EOF
