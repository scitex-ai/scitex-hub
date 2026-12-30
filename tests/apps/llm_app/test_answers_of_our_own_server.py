"""What our own Qwen server (vLLM) really answers when a reply is cut off.

Measured on the live service, 2026-12-23, and repeated here by a local HTTP server:

* not streamed, a cut-off call is valid JSON with the unfinished argument left out;
  streamed, its arguments are what had come so far;
* a request that leaves no room is no error: the answer is shortened and ends with
  ``length`` (130,846 tokens of request, limit 8192: 226 came);
* one person of 30 gets 13 to 17 tokens a second.

Real pieces: the turn loop, an action that writes a file, HTTP.
"""

import json

import pytest
from asgiref.sync import async_to_sync
from django.test import override_settings
from django.utils import translation

from apps.infra.llm_app.assistant import transport
from apps.infra.llm_app.assistant.actions import ActionResult, AssistantAction
from apps.infra.llm_app.assistant.call_arguments import CUT_CALL_ERROR
from apps.infra.llm_app.assistant.destinations import _entry
from apps.infra.llm_app.assistant.reply_limit import silence_seconds
from apps.infra.llm_app.assistant.turn import assistant_events
from apps.infra.llm_app.models import AssistantStep
from tests.apps.llm_app.limited_answers import LimitedProvider, cut_call
from tests.apps.llm_app.scitex_way_workspace import chunks, project_context

pytestmark = pytest.mark.django_db(transaction=True)

WINDOW = 131_072
NEW_CONVERSATION = (
    "会話が長くなり、AI が読める量の上限に達しました。新しい会話を始めてください。"
)
TOO_SLOW = "時間がかかりすぎたため、答えを途中で止めました。"
SCHEMA = {
    "type": "object",
    "properties": {"file": {"type": "string"}, "text": {"type": "string"}},
    "required": ["file", "text"],
}
#: The two shapes that were measured, and one nobody could tell from a whole call.
NOT_STREAMED = json.dumps({"file": "story.txt"})
STREAMED = '{"file": "story.txt", "text": "Once upon a ti'
LOOKS_WHOLE = json.dumps({"file": "story.txt", "text": "Once upon a ti"})
#: vLLM's own words.
LIMIT_TOO_LARGE = (
    "max_tokens=200000 cannot be greater than max_model_len=131072. Please request "
    "fewer output tokens. (parameter=max_tokens, value=200000)"
)
REQUEST_TOO_LONG = (
    "This model's maximum context length is 131072 tokens. However, your prompt "
    "contains 131526 input tokens, which exceeds this limit even without any output "
    "tokens. Please reduce the length of the input prompt. (parameter=input_tokens, "
    "value=131526)"
)


def _call(arguments, **more):
    return {"tool_calls": [cut_call("save_text", arguments)], **more}


@pytest.fixture(params=[True, False], ids=["our own", "not ours"])
def turn(request, way_pane, compiled_catalogs):
    """One turn with a tool that writes a file; ``(events, provider)``."""
    ctx, root = project_context()

    def save_text(_ctx, arguments):
        (root / arguments["file"]).write_text(arguments.get("text", ""))
        return ActionResult({"ok": True})

    def ask(replies, *, tools=True, destructive=False, **entry):
        action = AssistantAction(
            name="save_text",
            app="demo",
            title="Save a text",
            description="Save a text.",
            parameters=SCHEMA,
            run=save_text,
            destructive=destructive,
        )
        own = {"self_hosted": ask.own, "tools": tools, **entry}
        messages = [{"role": "user", "content": "Save a story."}]

        async def collect(destination):
            return [
                event
                async for event in assistant_events(
                    destination, messages, ctx=ctx, actions=[action], language="ja"
                )
            ]

        with LimitedProvider(replies) as provider:
            destination = _entry(
                {"provider": "P", "model": "m", "api_base": provider.base, **own}
            )
            events = async_to_sync(collect)(destination)
        return events, provider

    ask.own, ask.file, ask.user = request.param, root / "story.txt", ctx.user
    return ask


def _of(events, kind):
    return [e for e in events if e["type"] == kind]


# --- 1. a cut-off call may look whole ---------------------------------------------

SHAPES = pytest.mark.parametrize(
    "arguments",
    [NOT_STREAMED, STREAMED, LOOKS_WHOLE, "{}", ""],
    ids=["a field left out", "as far as it came", "looks whole", "none", "nothing"],
)


@pytest.mark.guards(defect="a cut-off call that was valid JSON would have run")
@SHAPES
def test_no_call_of_a_cut_off_answer_runs(turn, arguments):
    # Arrange
    replies = [_call(arguments, finish="length"), {"content": "短くします。"}]
    # Act
    events, _provider = turn(replies)
    # Assert
    statuses = [e["status"] for e in _of(events, "tool_end")]
    assert (turn.file.exists(), statuses) == (False, ["refused"])


@SHAPES
def test_no_call_of_a_cut_off_answer_waits_for_a_confirmation(turn, arguments):
    # Arrange
    replies = [_call(arguments, finish="length"), {"content": "短くします。"}]
    # Act
    events, _provider = turn(replies, destructive=True)
    # Assert
    waiting = AssistantStep.objects.filter(status="needs_confirmation").exists()
    assert (_of(events, "confirm"), waiting) == ([], False)


def test_a_whole_call_beside_the_cut_one_does_not_run_either(turn):
    # Arrange
    calls = [cut_call("save_text", LOOKS_WHOLE), cut_call("save_text", STREAMED, "c2")]
    replies = [{"tool_calls": calls, "finish": "length"}, {"content": "短くします。"}]
    # Act
    turn(replies)
    # Assert
    assert not turn.file.exists()


def test_the_model_is_told_that_its_answer_was_cut_off(turn):
    # Arrange
    replies = [_call(NOT_STREAMED, finish="length"), {"content": "短くします。"}]
    # Act
    _events, provider = turn(replies)
    # Assert
    results = [m for m in provider.requests[1]["messages"] if m["role"] == "tool"]
    assert [json.loads(m["content"])["error"] for m in results] == [CUT_CALL_ERROR]


def test_a_cut_off_answer_with_any_call_is_counted_as_one(turn, caplog):
    # Arrange
    replies = [_call(LOOKS_WHOLE, finish="length"), {"content": "短くします。"}]
    # Act
    turn(replies)
    # Assert
    assert "visible=no tool_call=yes why=limit" in caplog.text


@pytest.mark.parametrize("destructive", [False, True], ids=["plain", "to confirm"])
def test_a_call_without_a_required_field_does_not_run(turn, destructive):
    # Arrange: the answer was not cut off.
    replies = [_call(NOT_STREAMED, finish="tool_calls"), {"content": "すみません。"}]
    # Act
    events, _provider = turn(replies, destructive=destructive)
    # Assert
    (end,) = _of(events, "tool_end")
    assert (turn.file.exists(), _of(events, "confirm"), end["status"]) == (
        False,
        [],
        "failed",
    )


def test_the_model_is_told_which_field_is_missing(turn):
    # Arrange
    replies = [_call(NOT_STREAMED, finish="tool_calls"), {"content": "すみません。"}]
    # Act
    _events, provider = turn(replies)
    # Assert
    result = provider.requests[1]["messages"]
    (error,) = [
        json.loads(m["content"])["error"] for m in result if m["role"] == "tool"
    ]
    assert error == "Not run: missing required argument(s): text."


def test_a_whole_call_runs(turn):
    # Arrange
    replies = [_call(LOOKS_WHOLE, finish="tool_calls"), {"content": "保存しました。"}]
    # Act
    turn(replies)
    # Assert
    assert turn.file.read_text() == "Once upon a ti"


# --- 2. the conversation left no room ----------------------------------------------

NO_ROOM = {"finish": "length", "usage": (130_846, 226)}


@pytest.mark.parametrize("content", ["途中まで", None], ids=["text", "nothing"])
def test_an_answer_that_filled_the_context_asks_for_a_new_conversation(turn, content):
    # Arrange
    replies = [{"content": content, **NO_ROOM}]
    # Act
    events, _provider = turn(replies, context_tokens=WINDOW)
    # Assert
    (cut,) = _of(events, "cut_off")
    assert (cut["text"], "continue_prompt" in cut) == (NEW_CONVERSATION, False)


def test_an_answer_far_below_its_limit_means_the_same(turn):
    # Arrange: the host did not state the model's context.
    replies = [{"content": "途中まで", **NO_ROOM}]
    # Act
    events, _provider = turn(replies)
    # Assert
    assert _of(events, "cut_off")[0]["text"] == NEW_CONVERSATION


def test_an_answer_that_used_its_limit_is_only_too_long(turn):
    # Arrange
    replies = [{"content": "途中まで", "finish": "length"}]
    # Act
    events, _provider = turn(replies, context_tokens=WINDOW)
    # Assert
    assert "continue_prompt" in _of(events, "cut_off")[0]


def test_a_call_cut_off_by_a_full_context_is_not_asked_for_again(turn):
    # Arrange
    replies = [_call(NOT_STREAMED, **NO_ROOM), {"content": "?"}]
    # Act
    events, provider = turn(replies, context_tokens=WINDOW)
    # Assert
    said = [e["text"] for e in _of(events, "cut_off")]
    assert (len(provider.requests), said) == (1, [NEW_CONVERSATION])


def test_a_full_context_is_counted_as_that(turn, caplog):
    # Arrange
    # Act
    turn([{"content": None, **NO_ROOM}], context_tokens=WINDOW)
    # Assert
    assert "visible=no tool_call=no why=context" in caplog.text


TOOLS = pytest.mark.parametrize("tools", [True, False], ids=["tools", "no tools"])


@TOOLS
def test_a_request_longer_than_the_context_asks_for_a_new_conversation(turn, tools):
    # Arrange
    replies = [{"error": (400, REQUEST_TOO_LONG)}, {"content": "?"}]
    # Act
    events, provider = turn(replies, tools=tools)
    # Assert
    said = [e["text"] for e in _of(events, "cut_off")]
    assert (len(provider.requests), said, _of(events, "error")) == (
        1,
        [NEW_CONVERSATION],
        [],
    )


@TOOLS
def test_a_limit_above_the_context_is_asked_for_smaller(turn, tools):
    # Arrange
    replies = [{"error": (400, LIMIT_TOO_LARGE)}, {"content": "答え"}]
    # Act
    events, provider = turn(replies, tools=tools, reply_tokens=200_000)
    # Assert
    small = 1000 if tools else 2048
    sent = [request["max_tokens"] for request in provider.requests]
    assert (sent, "".join(chunks(events))) == ([200_000, small], "答え")


# --- 3. a slow answer is no dead server ---------------------------------------------


def test_only_our_own_models_are_streamed_when_they_have_tools(turn):
    # Arrange
    # Act
    _events, provider = turn([{"content": "答え"}])
    # Assert
    assert bool(provider.requests[0].get("stream")) is turn.own


def test_two_calls_are_put_together_from_the_stream():
    # Arrange
    calls = [cut_call("a", '{"x": 1}'), cut_call("b", '{"y": "２"}', "c2")]
    reply = {"content": "二つ呼びます。", "tool_calls": calls, "finish": "tool_calls"}
    with LimitedProvider([reply]) as provider:
        entry = _entry(
            {"provider": "P", "model": "m", "api_base": provider.base}
            | {"self_hosted": True}
        )
        # Act
        message = transport.complete(entry, [{"role": "user", "content": "q"}])
    # Assert
    assert (message["content"], message["tool_calls"]) == ("二つ呼びます。", calls)


@pytest.fixture
def one_second():
    """A turn of one second against a server that is silent for three."""
    with override_settings(SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS=1):
        yield {"stall": 3}


@TOOLS
def test_the_end_of_the_turns_time_is_said(turn, one_second, tools):
    # Arrange
    replies = [{"reasoning": "...", **one_second}]
    # Act
    events, _provider = turn(replies, tools=tools)
    # Assert
    (cut,) = _of(events, "cut_off")
    assert (cut["text"].startswith(TOO_SLOW), "continue_prompt" in cut) == (True, False)


@TOOLS
def test_what_had_come_by_then_is_shown_and_can_go_on(turn, one_second, tools):
    # Arrange: a round that is not streamed shows nothing before its end.
    streamed = turn.own or not tools
    # Act
    events, _provider = turn([{"content": "ここまで", **one_second}], tools=tools)
    # Assert
    (cut,) = _of(events, "cut_off")
    assert ("".join(chunks(events)), "continue_prompt" in cut) == (
        ("ここまで", True) if streamed else ("", False)
    )


def test_a_call_that_was_being_written_then_does_not_run(turn, one_second):
    # Arrange
    replies = [_call(LOOKS_WHOLE, **one_second)]
    # Act
    turn(replies)
    # Assert
    assert not turn.file.exists()


def test_the_turn_really_ends_in_time(turn, one_second):
    # Arrange
    replies = [{"content": "ここまで", **one_second}]
    # Act
    turn(replies)
    # Assert
    step = AssistantStep.objects.get(user=turn.user, kind="model")
    assert (step.status, step.duration_ms < 2500) == ("timeout", True)


@pytest.mark.parametrize("own, seconds", [(True, 300), (False, 60)])
def test_the_timeout_of_our_own_models_guards_the_silence_only(own, seconds):
    # Arrange
    entry = _entry(
        {"provider": "P", "model": "m", "api_base": "http://127.0.0.1:9/v1"}
        | {"self_hosted": own}
    )
    # Act
    silence = silence_seconds(entry)
    # Assert
    assert silence == seconds


def test_the_sentences_are_in_english_too():
    # Arrange
    from apps.infra.llm_app.assistant.reply_end import CONTEXT, cut_off_event

    # Act
    with translation.override("en"):
        event = cut_off_event(visible=True, why=CONTEXT)
    # Assert
    assert event["text"] == (
        "The conversation has become longer than this AI can read. "
        "Please start a new conversation."
    )


# EOF
