"""The chats outside the managed assistant do not show invented data either.

A user with their own AI key, and the SciTeX-funded chat: both through their
HTTP entry points, with the invented answer of dev, 2026-12-23
(test_assistant_invented_data.py).

Real pieces: the views, the tool loops, LiteLLM, a real ``scitex.apis`` plugin
and a local OpenAI-compatible server standing in for the AI provider.
"""

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.auth_app.models import EmailVerification
from apps.infra.integrations_app.models import IntegrationConnection
from apps.infra.llm_app.assistant.reply_check import invented_data_line
from apps.infra.llm_app.models import LLMConnection
from tests.apps.llm_app.answers_test_api import PACKAGE
from tests.apps.llm_app.test_assistant_app_operations import _user_project
from tests.apps.llm_app.test_assistant_app_places import answers_app  # noqa: F401
from tests.apps.llm_app.test_assistant_invented_data import ASK, CANNOT, REAL
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream
from tests.apps.llm_app.test_chat_turn_tools import umbrella  # noqa: F401

RATIOS = "answers_demo_surveys_ratios"
#: What the plugin's ``surveys.ratios`` returns, and one value it does not.
READ = "資料から抜き出しました。\n\n| 2026年8月 | 1.07 |\n| 2026年9月 | 1.09 |"
ONE_MORE = f"{READ}\n| 2026年10月 | 1.35 |"
IMAGE = {"mime": "image/png", "base64": "iVBORw0KGgo="}

pytestmark = pytest.mark.django_db(transaction=True)


class _OpenAI:
    """Answers chat completions from a script of messages, whole or streamed."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def __enter__(self):
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                provider.requests.append(body)
                reply = {"role": "assistant", **provider.replies.pop(0)}
                stream = bool(body.get("stream"))
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "text/event-stream" if stream else "application/json",
                )
                self.end_headers()
                if not stream:
                    usage = {
                        "prompt_tokens": 9,
                        "completion_tokens": 9,
                        "total_tokens": 18,
                    }
                    choice = {"index": 0, "message": reply, "finish_reason": "stop"}
                    self._write(
                        {**self._head(body), "choices": [choice], "usage": usage}
                    )
                    return
                calls = [
                    {"index": i, **call}
                    for i, call in enumerate(reply.pop("tool_calls", []))
                ]
                if calls:
                    reply["tool_calls"] = calls
                for delta, end in ((reply, None), ({}, "stop")):
                    choice = {"index": 0, "delta": delta, "finish_reason": end}
                    self.wfile.write(b"data: ")
                    self._write({**self._head(body), "choices": [choice]})
                    self.wfile.write(b"\n\n")
                self.wfile.write(b"data: [DONE]\n\n")

            @staticmethod
            def _head(body):
                kind = (
                    "chat.completion.chunk" if body.get("stream") else "chat.completion"
                )
                return {"id": "c", "object": kind, "created": 1, "model": body["model"]}

            def _write(self, data):
                self.wfile.write(json.dumps(data).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join()


def _tool_call():
    function = {"name": RATIOS, "arguments": "{}"}
    return {
        "content": None,
        "tool_calls": [{"id": "c1", "type": "function", "function": function}],
    }


def _ask(user, view, replies, *, attachments=(), project="survey", language="en"):
    """One question to *view*; ``(the JSON or the events, the provider)``."""
    client = Client()
    client.force_login(user)
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
    with (
        _OpenAI(replies) as provider,
        override_settings(SCITEX_HUB_AI_CHAT_ENDPOINTS={"openai": provider.base}),
    ):
        now = client.get(reverse("llm_app:api_current_model")).json()
        response = client.post(
            reverse(f"llm_app:{view}"),
            {
                "prompt": ASK,
                "destination_id": now["destination"]["id"],
                "attachments": list(attachments),
                "context": {
                    "page": f"/apps/{PACKAGE}/?project={user.username}/{project}",
                    "project_slug": f"{user.username}/{project}",
                },
            },
            content_type="application/json",
        )
        answer = _stream(response) if response.streaming else response.json()
    return answer, provider


def _texts(events):
    """The events that make the answer's text."""
    return [(e["type"], e["text"]) for e in events if e["type"] in ("chunk", "replace")]


@pytest.fixture
def own_key(answers_app, umbrella):  # noqa: F811
    """A user with an AI key of their own, in a project of an app with tools."""
    user, _project, _root = _user_project(answers_app, "own-key")
    connection = IntegrationConnection(user=user, service="openai", status="active")
    connection.set_api_key("not-a-real-key")
    connection.save()
    LLMConnection.objects.update_or_create(
        connection=connection, defaults={"default_model": "gpt-4o"}
    )
    with override_settings(
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=False,
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(PACKAGE,),
        SCITEX_API_ENABLED_OPERATIONS=(f"{PACKAGE}.surveys.ratios",),
    ):
        yield user


@pytest.fixture
def funded():
    """A user without a key, on the allowance SciTeX pays."""
    user = User.objects.create_user("funded", email="funded@example.com")
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    with override_settings(
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=False,
        SCITEX_FUNDED_CHAT_ENABLED=True,
        SCITEX_FUNDED_CHAT_PROVIDER="openai",
        SCITEX_FUNDED_CHAT_MODEL="gpt-4o-mini",
        SCITEX_FUNDED_CHAT_API_KEY="not-a-real-key",
        SCITEX_FUNDED_CHAT_GLOBAL_DAILY_CAP_USD="5",
        SCITEX_FUNDED_CHAT_PROVIDER_DAILY_CAP_USD="3",
        SCITEX_FUNDED_CHAT_MAX_REQUEST_COST_USD="0.05",
    ):
        yield user


# --- the user's own key ---------------------------------------------------------


@pytest.mark.guards(defect="own-key users were shown invented values as read")
def test_an_invented_table_is_taken_back_from_the_stream(own_key):
    # Arrange
    replies = [{"content": REAL}]
    # Act
    events, _provider = _ask(own_key, "api_chat_stream", replies)
    # Assert
    assert _texts(events) == [("chunk", REAL), ("replace", invented_data_line("en"))]


def test_the_whole_answer_holds_no_invented_table(own_key):
    # Arrange
    replies = [{"content": REAL}]
    # Act
    answer, _provider = _ask(own_key, "api_chat", replies)
    # Assert
    assert answer["text"] == invented_data_line("en")


def test_the_sentence_is_in_the_language_of_the_page(own_key):
    # Arrange
    replies = [{"content": REAL}]
    # Act
    events, _provider = _ask(
        own_key, "api_chat_stream", replies, language="ja"
    )
    # Assert
    assert _texts(events)[-1] == ("replace", invented_data_line("ja"))


@pytest.mark.parametrize("view", ["api_chat", "api_chat_stream"])
def test_no_second_request_is_paid_with_the_users_key(own_key, view):
    # Arrange
    replies = [{"content": REAL}, {"content": "not asked for"}]
    # Act
    _answer, provider = _ask(own_key, view, replies)
    # Assert
    assert len(provider.requests) == 1


def test_values_a_tool_returned_stay_in_the_stream(own_key):
    # Arrange
    replies = [_tool_call(), {"content": READ}]
    # Act
    events, _provider = _ask(own_key, "api_chat_stream", replies)
    # Assert
    assert _texts(events) == [("chunk", READ)]


def test_values_a_tool_returned_stay_in_the_whole_answer(own_key):
    # Arrange
    replies = [_tool_call(), {"content": READ}]
    # Act
    answer, _provider = _ask(own_key, "api_chat", replies)
    # Assert
    assert answer["text"] == READ


def test_a_value_no_tool_returned_is_named_under_the_streamed_reply(own_key):
    # Arrange
    replies = [_tool_call(), {"content": ONE_MORE}]
    # Act
    events, _provider = _ask(own_key, "api_chat_stream", replies)
    # Assert
    assert _texts(events) == [
        ("chunk", ONE_MORE),
        ("chunk", "\n\nNumbers without a source found: 1.35"),
    ]


def test_a_value_no_tool_returned_is_named_under_the_whole_answer(own_key):
    # Arrange
    replies = [_tool_call(), {"content": ONE_MORE}]
    # Act
    answer, _provider = _ask(own_key, "api_chat", replies)
    # Assert
    assert answer["text"] == f"{ONE_MORE}\n\nNumbers without a source found: 1.35"


def test_a_tool_that_failed_read_nothing(own_key):
    # Arrange: the project named in the page is not one of the user's.
    replies = [_tool_call(), {"content": REAL}]
    # Act
    answer, _provider = _ask(own_key, "api_chat", replies, project="nowhere")
    # Assert
    assert answer["text"] == invented_data_line("en")


def test_an_honest_reply_stays(own_key):
    # Arrange
    replies = [{"content": CANNOT}]
    # Act
    events, _provider = _ask(own_key, "api_chat_stream", replies)
    # Assert
    assert _texts(events) == [("chunk", CANNOT)]


def test_values_read_from_an_attached_image_stay(own_key):
    # Arrange
    replies = [{"content": REAL}]
    # Act
    events, _provider = _ask(own_key, "api_chat_stream", replies, attachments=[IMAGE])
    # Assert
    assert _texts(events) == [("chunk", REAL)]


def test_the_log_says_that_the_reply_was_replaced(own_key, caplog):
    # Arrange
    caplog.set_level(logging.INFO, logger="apps.infra.llm_app.assistant.direct_reply")
    # Act
    _ask(own_key, "api_chat", [{"content": REAL}])
    # Assert
    assert "kind=check name=invented_data status=replaced" in caplog.text


# --- the funded chat ------------------------------------------------------------


@pytest.mark.guards(defect="funded users were shown invented values as read")
def test_a_funded_stream_never_holds_the_invented_table(funded):
    # Arrange
    replies = [{"content": REAL}]
    # Act
    events, _provider = _ask(funded, "api_chat_stream", replies)
    # Assert
    assert _texts(events) == [("chunk", invented_data_line("en", can_read=False))]


def test_a_funded_whole_answer_holds_no_invented_table(funded):
    # Arrange
    replies = [{"content": REAL}]
    # Act
    answer, _provider = _ask(funded, "api_chat", replies)
    # Assert
    assert answer["text"] == invented_data_line("en", can_read=False)


def test_a_funded_honest_reply_stays(funded):
    # Arrange
    replies = [{"content": CANNOT}]
    # Act
    answer, _provider = _ask(funded, "api_chat", replies)
    # Assert
    assert answer["text"] == CANNOT


# EOF
