"""An answer that ends at the output limit says so; half a tool call never runs.

Measured on 2026-12-23 with 30 people at once on our own Qwen model: 29 of 130
answers were cut off unsaid at 2048 tokens and 6 showed nothing at all, because
nothing here read ``finish_reason`` / ``stop_reason``.

Real pieces: the views, the turn and tool loops, LiteLLM, real ``scitex.apis``
plugins and a local HTTP server standing in for the AI provider.
"""

import json
import logging

import pytest
from django.conf import settings
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.integrations_app.models import IntegrationConnection
from apps.infra.llm_app.assistant.call_arguments import (
    CUT_CALL_ERROR,
    read_call,
    whole_arguments,
)
from apps.infra.llm_app.assistant.reply_end import split_text
from apps.infra.llm_app.models import AssistantStep, LLMConnection
from tests.apps.llm_app.answers_test_api import PACKAGE as ANSWERS
from tests.apps.llm_app.limited_answers import LimitedProvider, cut_call
from tests.apps.llm_app.test_assistant_app_operations import (
    DELETE,
    GENERATE,
    PACKAGE,
    _user_project,
)
from tests.apps.llm_app.test_assistant_app_places import answers_app  # noqa: F401
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream
from tests.apps.llm_app.test_chat_turn_tools import umbrella  # noqa: F401
from tests.apps.llm_app.test_direct_chat_invented_data import (  # noqa: F401
    RATIOS,
    REAL,
    funded,
    own_key,
)

pytestmark = pytest.mark.django_db(transaction=True)

STOPPED = "答えが長くなりすぎて、途中で止まりました。"
NOTHING = (
    "AI が考えるだけで 1 回分の長さを使い切り、答えを書けませんでした。"
    "もう一度お試しいただくか、1 つずつお尋ねください。"
)
HALF = {"content": "これは答えの前半で", "finish": "length"}
THINKING = {"reasoning": "secret-thought", "finish": "length"}
HALF_CALL = {"tool_calls": [cut_call(GENERATE, '{"title": "CP')], "finish": "length"}
QUESTION = "secret-question"


def _ask(user, replies, *, view="api_chat_stream", package=PACKAGE, service=None):
    """One question; ``(the events or the JSON, the provider)``."""
    client = Client()
    client.force_login(user)
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = "ja"
    ref = f"{user.username}/survey"
    with LimitedProvider(replies) as provider:
        if callable(service):
            service(provider.base)
            endpoints = {}
        else:
            # Anthropic's own path is added by LiteLLM.
            root = provider.root if service == "anthropic" else provider.base
            endpoints = {service: root}
        with override_settings(SCITEX_HUB_AI_CHAT_ENDPOINTS=endpoints):
            now = client.get(reverse("llm_app:api_current_model")).json()
            response = client.post(
                reverse(f"llm_app:{view}"),
                {
                    "prompt": QUESTION,
                    "destination_id": now["destination"]["id"],
                    "context": {
                        "page": f"/apps/{package}/?project={ref}",
                        "project_slug": ref,
                    },
                },
                content_type="application/json",
            )
            answer = _stream(response) if response.streaming else response.json()
    return answer, provider


def _said(answer):
    """What stands under the answer: ``(can be continued, text)``, or None."""
    if isinstance(answer, dict):
        cut = answer["cut_off"]
    else:
        cut = next((e for e in answer if e["type"] == "cut_off"), None)
    return cut and ("continue_prompt" in cut, cut["text"])


def _text(events):
    return "".join(e["text"] for e in events if e["type"] == "chunk")


@pytest.fixture(
    params=[(True, False), (False, False), (True, True), (False, True)],
    ids=["tools", "no tools", "own with tools", "own without tools"],
)
def pane(request, demo_app, default_destination, compiled_catalogs):
    """The managed pane, on a destination with and without tools."""
    user, *_ = _user_project(demo_app, "limit")

    def ask(replies, view="api_chat_stream"):
        return _ask(user, replies, view=view, service=default_destination)

    tools, own = request.param
    ask.limit = 16384 if own else 1000 if tools else 2048
    ask.tries = 2 if own else 1  # second_try.py
    with override_settings(
        SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=tools,
        SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED=own,
    ):
        yield ask


@pytest.fixture(params=[False, True], ids=["whole", "own, streamed"])
def tools_pane(request, demo_app, default_destination, compiled_catalogs):
    user, *_ = _user_project(demo_app, "limit")

    def ask(replies):
        return _ask(user, replies, service=default_destination)

    with override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED=request.param):
        yield ask


# --- (a) after some text, (b) after thinking only: the managed pane ---------------


@pytest.mark.guards(defect="29 of 130 answers were cut off and looked finished")
def test_a_half_answer_is_followed_by_the_sentence_and_the_offer(pane):
    # Arrange
    replies = [HALF]
    # Act
    events, _provider = pane(replies)
    # Assert
    offer = "「続きを書いて」と送ると、続きを書きます。"
    assert (_text(events), _said(events)) == (HALF["content"], (True, STOPPED + offer))


@pytest.mark.guards(defect="6 of 130 people saw nothing at all")
def test_an_answer_of_thinking_only_says_so(pane):
    # Arrange
    replies = [THINKING] * pane.tries
    # Act
    events, _provider = pane(replies)
    # Assert
    assert (_text(events), _said(events)) == ("", (False, NOTHING))


def test_an_answer_of_thinking_only_is_asked_for_once_more_at_most(pane):
    # Arrange
    replies = [THINKING, THINKING, THINKING]
    # Act
    _events, provider = pane(replies)
    # Assert
    assert len(provider.requests) == pane.tries


def test_a_whole_answer_has_no_sentence(pane):
    # Arrange
    replies = [{"content": "これで全部です。"}]
    # Act
    events, _provider = pane(replies)
    # Assert
    assert _said(events) is None


def test_an_invented_answer_that_is_taken_back_offers_no_rest(pane):
    # Arrange
    replies = [{"content": REAL, "finish": "length"}] * 3
    # Act
    events, _provider = pane(replies)
    # Assert
    assert _said(events) is None


def test_the_answer_sent_whole_has_the_sentence_too(pane):
    # Arrange
    replies = [HALF]
    # Act
    answer, _provider = pane(replies, view="api_chat")
    # Assert
    assert _said(answer)[1].startswith(STOPPED)


@pytest.mark.parametrize(
    "reply, visible", [(HALF, "yes"), (THINKING, "no")], ids=["text", "thinking"]
)
def test_it_is_counted_with_model_limit_and_visibility(pane, caplog, reply, visible):
    # Arrange
    # Act
    pane([reply] * pane.tries)
    # Assert
    assert (
        f"output limit: model=default-model limit={pane.limit} visible={visible}"
        in caplog.text
    )


def test_the_count_holds_no_text_of_the_conversation(pane, caplog):
    # Arrange
    caplog.set_level(logging.INFO)
    # Act
    pane([THINKING] * pane.tries)
    # Assert
    lines = [r.getMessage() for r in caplog.records if "output limit" in r.getMessage()]
    assert len(lines) == pane.tries and "secret" not in "".join(lines)


# --- (c) in the middle of a tool call ---------------------------------------------


def test_half_a_call_does_not_run_and_its_tag_says_why(tools_pane):
    # Arrange
    replies = [HALF_CALL, {"content": "短くします。"}]
    # Act
    events, _provider = tools_pane(replies)
    # Assert
    end = next(e for e in events if e["type"] == "tool_end")
    note = "実行していません（AI の答えが途中で切れました）"
    assert (end["status"], end["note"]) == ("refused", note)


def test_a_call_without_a_word_of_its_arguments_does_not_run(tools_pane):
    # Arrange
    call = {"tool_calls": [cut_call(GENERATE, "")], "finish": "length"}
    # Act
    events, _provider = tools_pane([call, {"content": "短くします。"}])
    # Assert
    assert [e["status"] for e in events if e["type"] == "tool_end"] == ["refused"]


@pytest.mark.guards(defect="half a delete was put before the user to confirm")
@pytest.mark.parametrize("finish", ["length", "tool_calls"])
def test_half_a_delete_is_not_offered_for_confirmation(tools_pane, finish):
    # Arrange: some servers name another reason although the call is broken.
    call = {"tool_calls": [cut_call(DELETE, '{"id": "fi')], "finish": finish}
    # Act
    events, _provider = tools_pane([call, {"content": "やめます。"}])
    # Assert
    waiting = AssistantStep.objects.filter(status="needs_confirmation").exists()
    assert (waiting, [e for e in events if e["type"] == "confirm"]) == (False, [])


def test_the_model_may_write_the_call_once_more(tools_pane):
    # Arrange
    whole = {"tool_calls": [cut_call(GENERATE, '{"title": "CPI"}')]}
    # Act
    events, _provider = tools_pane([HALF_CALL, whole, {"content": "できました。"}])
    # Assert
    assert [e["status"] for e in events if e["type"] == "tool_end"] == ["refused", "ok"]


def test_a_call_cut_off_twice_ends_the_turn_with_the_sentence(tools_pane):
    # Arrange
    replies = [HALF_CALL, HALF_CALL, HALF_CALL]
    # Act
    events, provider = tools_pane(replies)
    # Assert
    assert (len(provider.requests), _said(events)) == (2, (False, NOTHING))


def test_the_provider_gets_no_broken_arguments_back(tools_pane):
    # Arrange: vLLM refuses a request whose earlier arguments are not JSON.
    replies = [HALF_CALL, {"content": "短くします。"}]
    # Act
    _events, provider = tools_pane(replies)
    # Assert
    said, result = [
        m
        for m in provider.requests[1]["messages"]
        if m.get("tool_calls") or m["role"] == "tool"
    ]
    assert (
        said["tool_calls"][0]["function"]["arguments"],
        json.loads(result["content"])["error"],
    ) == ("{}", CUT_CALL_ERROR)


def test_a_call_the_server_left_in_the_text_is_no_answer(tools_pane):
    # Arrange: what vLLM's tool parser returns for a call without its end.
    text = f'<tool_call>\n{{"name": "{GENERATE}", "arguments": {{"title": "CP'
    replies = [{"content": text, "finish": "length"}, {"content": "短くします。"}]
    # Act
    events, _provider = tools_pane(replies)
    # Assert
    statuses = [e["status"] for e in events if e["type"] == "tool_end"]
    assert (statuses, _text(events)) == (["refused"], "短くします。")


@pytest.mark.parametrize(
    "text, readable",
    [
        ("答え\n<tool_call>\n<function=x_y>\n<par", "答え"),
        ("<think>考え中", ""),
        ("<think>考えた</think>答えの前半", "<think>考えた</think>答えの前半"),
        ("前半", "前半"),
    ],
)
def test_only_an_open_part_is_taken_out_of_the_text(text, readable):
    # Arrange
    # Act
    shown, *_ = split_text(text)
    # Assert
    assert shown == readable


@pytest.mark.parametrize(
    "raw, arguments",
    [
        ('{"a": 1}', {"a": 1}),
        ("", {}),
        (None, {}),
        ('{"a": 1', None),
        ("[1]", None),
    ],
)
def test_arguments_are_a_whole_object_or_nothing(raw, arguments):
    # Arrange
    # Act
    found = whole_arguments(raw)
    # Assert
    assert found == arguments


def test_a_tool_without_a_schema_takes_any_object():
    # Arrange
    call = cut_call("a", '{"x": 1}')
    # Act
    read = read_call(call, None, cut=False)
    # Assert
    assert read == ({"x": 1}, "")


# --- a user's own key: OpenAI's word and Anthropic's, whole and streamed ----------


@pytest.fixture(params=["openai", "anthropic"])
def keyed(request, own_key, compiled_catalogs):  # noqa: F811
    connection = IntegrationConnection.objects.get(user=own_key)
    connection.service = request.param
    connection.save()
    model = {"openai": "gpt-4o", "anthropic": "claude-haiku-4-5-20251001"}
    LLMConnection.objects.filter(connection=connection).update(
        default_model=model[request.param]
    )

    def ask(replies, view):
        return _ask(own_key, replies, view=view, package=ANSWERS, service=request.param)

    return ask


VIEWS = pytest.mark.parametrize("view", ["api_chat", "api_chat_stream"])


@VIEWS
@pytest.mark.parametrize(
    "reply, can_continue", [(HALF, True), (THINKING, False)], ids=["text", "thinking"]
)
def test_an_own_key_user_is_told(keyed, view, reply, can_continue):
    # Arrange
    # Act
    answer, _provider = keyed([reply], view)
    # Assert
    said = _said(answer)
    begins = STOPPED if can_continue else NOTHING
    assert (said[0], said[1].startswith(begins)) == (can_continue, True)


@VIEWS
def test_an_own_key_user_s_whole_answer_has_no_sentence(keyed, view):
    # Arrange
    # Act
    answer, _provider = keyed([{"content": "これで全部です。"}], view)
    # Assert
    assert _said(answer) is None


@pytest.fixture
def own_openai(own_key, compiled_catalogs):  # noqa: F811
    def ask(replies, view):
        return _ask(own_key, replies, view=view, package=ANSWERS, service="openai")

    return ask


def _results(provider):
    """What the model read of its calls."""
    return [
        m["content"] for m in provider.requests[1]["messages"] if m["role"] == "tool"
    ]


@pytest.mark.guards(defect="half a call ran without arguments on a user's own key")
@VIEWS
@pytest.mark.parametrize("arguments", ['{"a": "x', "{}", '{"a": "x"}', ""])
def test_no_call_of_a_cut_off_own_key_answer_runs(own_openai, view, arguments):
    # Arrange
    call = {"tool_calls": [cut_call(RATIOS, arguments)], "finish": "length"}
    # Act
    _answer, provider = own_openai([call, {"content": "短くします。"}], view)
    # Assert
    assert _results(provider) == [CUT_CALL_ERROR]


@VIEWS
def test_an_own_key_call_without_a_required_field_does_not_run(own_openai, view):
    # Arrange: a tool the browser would carry out; the answer was not cut off.
    call = {"tool_calls": [cut_call("ui_action", '{"delay_ms": 1}')]}
    # Act
    answer, provider = own_openai([call, {"content": "すみません。"}], view)
    # Assert
    sent = [e for e in answer if isinstance(e, dict) and "args" in e]
    assert (_results(provider), sent) == (
        ["Not run: missing required argument(s): steps."],
        [],
    )


@VIEWS
def test_an_own_key_call_cut_off_twice_is_not_paid_for_again(own_openai, view):
    # Arrange
    call = {"tool_calls": [cut_call(RATIOS, '{"a": "x')], "finish": "length"}
    # Act
    answer, provider = own_openai([call] * 4, view)
    # Assert
    assert (len(provider.requests), _said(answer)) == (2, (False, NOTHING))


# --- the chat SciTeX pays for -----------------------------------------------------


@VIEWS
@pytest.mark.parametrize(
    "reply, can_continue", [(HALF, True), (THINKING, False)], ids=["text", "thinking"]
)
def test_a_funded_user_is_told(funded, compiled_catalogs, view, reply, can_continue):  # noqa: F811
    # Arrange
    # Act
    answer, _provider = _ask(funded, [reply], view=view, service="openai")
    # Assert
    said = _said(answer)
    begins = STOPPED if can_continue else NOTHING
    assert (said[0], said[1].startswith(begins)) == (can_continue, True)


def test_a_call_in_a_cut_off_funded_answer_is_nothing_to_run(funded, compiled_catalogs):  # noqa: F811
    # Arrange: this chat offers no tools.
    call = {"tool_calls": [cut_call(RATIOS, "{}")], "finish": "length"}
    # Act
    answer, provider = _ask(funded, [call], service="openai")
    # Assert
    assert (len(provider.requests), _said(answer)) == (1, (False, NOTHING))


# EOF
