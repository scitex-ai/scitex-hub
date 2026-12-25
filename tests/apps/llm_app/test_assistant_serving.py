"""The chosen destination serves the turn, or nobody does: never another model.

Operator, 2026-12-22: "Making it a fallback is not OK; switching by hand is
fine." Real HTTP endpoints stand in for the providers (OpenAI-compatible
servers on localhost); a closed port and a server answering 503 stand in for a
provider that is down. Keys come from files, so no environment is touched.
"""

import json
import logging
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import translation

from apps.infra.llm_app.assistant import destinations
from apps.infra.llm_app.assistant.history_clearance import WITHHELD_NOTE
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream

USER = "serving-owner"

FAST_RETRY = {
    "SCITEX_HUB_MANAGED_ASSISTANT_ENABLED": True,
    "SCITEX_HUB_ASSISTANT_HEALTH_CACHE_SECONDS": 0,
    "SCITEX_HUB_ASSISTANT_RETRY_INITIAL_SECONDS": 0.05,
    "SCITEX_HUB_ASSISTANT_RETRY_MAX_SECONDS": 0.1,
}


class _Endpoint:
    """A chat-completions server whose ``GET /models`` answers ``models_status``."""

    def __init__(self, reply="", models_status=200):
        self.reply = reply
        self.models_status = models_status
        self.chats = 0
        self.probes = 0
        #: The messages of each chat request, in order.
        self.messages = []
        self.keys = []
        #: When set, only this key is accepted (others get 401).
        self.accepted_key = ""
        #: The next this-many probes answer 503 (a serving-window switch).
        self.down_probes = 0
        #: Like Groq's Cloudflare: a Python-urllib agent gets 403 (error 1010).
        self.refuse_python_agent = False
        self.agents = []

    def __enter__(self):
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                endpoint.probes += 1
                endpoint.keys.append(self.headers.get("Authorization", ""))
                agent = self.headers.get("User-Agent", "")
                endpoint.agents.append(agent)
                status = endpoint.models_status
                if endpoint.refuse_python_agent and agent.startswith("Python-urllib"):
                    status = 403
                if endpoint.down_probes > 0:
                    endpoint.down_probes -= 1
                    status = 503
                if (
                    endpoint.accepted_key
                    and self.headers.get("Authorization")
                    != f"Bearer {endpoint.accepted_key}"
                ):
                    status = 401
                self.send_response(status)
                self.end_headers()
                self.wfile.write(b'{"data": []}')

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                endpoint.messages.append(body["messages"])
                endpoint.chats += 1
                endpoint.keys.append(self.headers.get("Authorization", ""))
                self.send_response(200)
                self.end_headers()
                chunk = {"choices": [{"delta": {"content": endpoint.reply}}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join()


def _closed_port_base() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}/v1"


@pytest.fixture
def keys(tmp_path):
    """A key directory with one key file per destination."""
    (tmp_path / "own-key").write_text("own-key\n")
    (tmp_path / "groq-key").write_text("groq-key\n")
    cache.clear()
    yield tmp_path
    cache.clear()


def _destinations(keys, own_base, groq_base, **own_extra):
    """Own AI (the user's default, still naming Groq as its old fallback), then Groq."""
    return json.dumps(
        [
            {
                "label": "Own AI",
                "provider": "OWN",
                "model": "own-model",
                "api_base": own_base,
                "api_key_file": str(keys / "own-key"),
                "default_for": [USER],
                "fallback": "Groq",
                "clearance": "internal",
                **own_extra,
            },
            {
                "label": "Groq",
                "provider": "Groq",
                "model": "gpt-oss-120b",
                "api_base": groq_base,
                "api_key_file": str(keys / "groq-key"),
                "clearance": "internal",
            },
        ]
    )


def _client(username=USER):
    client = Client()
    client.force_login(User.objects.create_user(username))
    return client


def _ids(client):
    listed = client.get(reverse("llm_app:api_current_model")).json()["destinations"]
    return {d["label"]: d["id"] for d in listed}


def _post(client, destination_id, prompt="hello", history=(), **extra):
    return _stream(
        client.post(
            reverse("llm_app:api_chat_stream"),
            {
                "prompt": prompt,
                "destination_id": destination_id,
                "history": list(history),
                **extra,
            },
            content_type="application/json",
        )
    )


def _turn(client, prompt="hello"):
    """``(waiting lines, answer text, error lines)`` of one turn on Own AI."""
    events = _post(client, _ids(client)["Own AI"], prompt)
    return (
        [e.get("text") for e in events if e["type"] == "waiting"],
        "".join(e["text"] for e in events if e["type"] == "chunk"),
        [e.get("message") for e in events if e["type"] == "error"],
    )


UNAVAILABLE = (
    "Own AI is unavailable right now. "
    "You can pick another model in the pane's model switcher."
)


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_a_down_destination_with_a_fallback_key_calls_no_other_model(keys):
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own", 503) as own:
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=_destinations(keys, own.base, groq.base),
        ):
            client = _client()

            # Act
            with translation.override("en"):
                result = _turn(client)

    # Assert
    assert (result, own.chats, groq.chats) == (([], "", [UNAVAILABLE]), 0, 0)


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_an_unreachable_destination_says_so_in_japanese(keys, compiled_catalogs):
    # Arrange
    with _Endpoint("Groq から") as groq:
        listed = _destinations(keys, _closed_port_base(), groq.base)
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=listed,
        ):
            client = _client()
            client.cookies["django_language"] = "ja"

            # Act
            result = _turn(client, "こんにちは")

    # Assert
    assert (result, groq.chats) == (
        (
            [],
            "",
            [
                "Own AI は現在利用できません。"
                "ペインのモデル切り替えで別のモデルを選べます。"
            ],
        ),
        0,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_the_non_streamed_turn_fails_with_the_same_line(keys):
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own", 503) as own:
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=_destinations(keys, own.base, groq.base),
        ):
            client = _client()

            # Act
            with translation.override("en"):
                response = client.post(
                    reverse("llm_app:api_chat"),
                    {"prompt": "hello", "destination_id": _ids(client)["Own AI"]},
                    content_type="application/json",
                )

    # Assert
    assert (
        response.status_code,
        response.json()["message"],
        response.json()["category"],
        own.chats + groq.chats,
    ) == (502, UNAVAILABLE, "model_unavailable", 0)


def test_a_fallback_key_is_logged_once_as_no_longer_supported(caplog, tmp_path):
    # Arrange
    listed = json.dumps(
        [
            {
                "label": "Warned once AI",
                "provider": "OWN",
                "model": "own-model",
                "api_base": "http://127.0.0.1:9/v1",
                "fallback": "default",
                "clearance": "public",
            }
        ]
    )
    caplog.set_level(logging.WARNING, logger=destinations.__name__)

    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=listed):
        destinations.catalog()
        destinations.catalog()

    # Assert
    assert [
        r.getMessage() for r in caplog.records if "Warned once AI" in r.getMessage()
    ] == [
        "assistant destination Warned once AI: fallback is no longer supported; "
        "switch models by hand in the pane"
    ]


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_an_answering_destination_serves_its_own_turn(keys):
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=_destinations(keys, own.base, groq.base),
        ):
            client = _client()

            # Act
            with translation.override("en"):
                result = _turn(client)

    # Assert
    assert (result, own.chats, groq.chats) == (([], "from own", []), 1, 0)


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_an_unlisted_destination_id_is_refused_not_replaced(keys):
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=_destinations(keys, own.base, groq.base),
        ):
            client = _client()

            # Act
            response = client.post(
                reverse("llm_app:api_chat_stream"),
                {"prompt": "hello", "destination_id": "not-a-listed-id"},
                content_type="application/json",
            )

    # Assert
    assert (response.status_code, own.chats + groq.chats) == (409, 0)


@pytest.mark.django_db(transaction=True)
@override_settings(**FAST_RETRY)
def test_a_short_gap_is_waited_out_on_the_same_model(keys, compiled_catalogs):
    # Arrange: the next two probes fail (the window is switching), then it answers.
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        own.down_probes = 2
        listed = _destinations(keys, own.base, groq.base, wait_through_gap_seconds=120)
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=listed,
        ):
            client = _client()
            client.cookies["django_language"] = "ja"

            # Act
            result = _turn(client, "こんにちは")

    # Assert
    assert (result, own.chats, groq.chats) == (
        (["切り替え中です。少しお待ちください…"], "from own", []),
        1,
        0,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(**FAST_RETRY)
def test_the_old_gap_key_name_still_waits_on_the_same_model(keys):
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        own.down_probes = 2
        listed = _destinations(keys, own.base, groq.base, fallback_after_seconds=120)
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=listed,
        ):
            client = _client()

            # Act
            with translation.override("en"):
                result = _turn(client)

    # Assert
    assert (result, own.chats, groq.chats) == (
        (["Switching over. Please wait a moment…"], "from own", []),
        1,
        0,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(**FAST_RETRY)
def test_an_outage_longer_than_the_gap_is_refused_and_later_turns_do_not_wait(keys):
    # Arrange: the endpoint stays down; the gap is one second.
    with _Endpoint("from groq") as groq, _Endpoint("from own", 503) as own:
        listed = _destinations(keys, own.base, groq.base, wait_through_gap_seconds=1)
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=listed,
        ):
            client = _client()

            # Act
            with translation.override("en"):
                first = _turn(client, "first")
                second = _turn(client, "second")

    # Assert
    assert (first, second, own.chats, groq.chats) == (
        (["Switching over. Please wait a moment…"], "", [UNAVAILABLE]),
        ([], "", [UNAVAILABLE]),
        0,
        0,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_HEALTH_CACHE_SECONDS=0,
)
def test_a_key_file_rotated_in_place_is_used_and_a_refused_or_empty_key_is_down(
    keys,
):
    # Arrange
    key_file = keys / "own-key"
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=_destinations(keys, own.base, groq.base),
        ):
            client = _client()

            # Act
            with translation.override("en"):
                key_file.write_text("window-1\n")
                own.accepted_key = "window-1"
                first = _turn(client, "first window")
                key_file.write_text("window-2\n")  # the next window's job rewrites it
                own.accepted_key = "window-2"
                second = _turn(client, "second window")
                own.accepted_key = "window-3"  # the file still holds window-2
                refused = _turn(client, "key not yet rotated")
                key_file.write_text("")  # emptied in place at the window's teardown
                emptied = _turn(client, "between windows")

    # Assert
    assert (
        [first, second, refused, emptied],
        own.chats,
        groq.chats,
        sorted(set(own.keys)),
    ) == (
        [
            ([], "from own", []),
            ([], "from own", []),
            ([], "", [UNAVAILABLE]),
            ([], "", [UNAVAILABLE]),
        ],
        2,
        0,
        ["Bearer window-1", "Bearer window-2"],
    )


class TestProbeUserAgent:
    """Groq's Cloudflare refuses "Python-urllib/*" with 403 (error 1010)."""

    def test_an_endpoint_refusing_python_urllib_is_up(self):
        from apps.infra.llm_app.assistant import serving

        with _Endpoint() as endpoint:
            endpoint.refuse_python_agent = True
            entry = destinations._entry(
                {"label": "Groq", "provider": "Groq", "model": "m", "api_base": endpoint.base}
            )
            assert serving._probe(entry) is True

    def test_the_probe_names_the_hub(self):
        from apps.infra.llm_app.assistant import serving

        with _Endpoint() as endpoint:
            entry = destinations._entry(
                {"label": "Groq", "provider": "Groq", "model": "m", "api_base": endpoint.base}
            )
            serving._probe(entry)
            assert endpoint.agents == [serving.PROBE_USER_AGENT]


def _said_to(destination_id, history, clearance="internal"):
    """*history* as the pane sends it: each message with the AI it was said to."""
    return [
        {**item, "destination_id": destination_id, "clearance": clearance}
        for item in history
    ]


def _conversation(messages):
    return [(m["role"], m["content"]) for m in messages if m["role"] != "system"]


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_a_model_switched_by_hand_gets_the_history_and_one_note(keys):
    # Arrange
    history = [
        {"role": "user", "text": "earlier question"},
        {"role": "assistant", "text": "earlier answer"},
    ]
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=_destinations(keys, own.base, groq.base),
        ):
            client = _client()
            ids = _ids(client)
            own_id, history = ids["Own AI"], _said_to(ids["Groq"], history)

            # Act
            with translation.override("en"):
                _post(client, own_id, "and now?", history, model_switched=True)
                _post(client, own_id, "and then?", history)

    # Assert
    switched, plain = own.messages
    note = "The user switched the AI model to Own AI; continue the conversation."
    assert (
        _conversation(switched),
        [m["content"] for m in switched[1:] if m["role"] == "system"],
        switched[-2]["content"],
        [m["content"] for m in plain[1:] if m["role"] == "system"],
    ) == (
        [
            ("user", "earlier question"),
            ("assistant", "earlier answer"),
            ("user", "and now?"),
        ],
        [note],
        note,
        [],
    )


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_HISTORY_TOKENS=3000,
)
def test_a_large_model_gets_the_whole_history_a_small_one_its_tail(keys):
    # Arrange: 40 turns of about 334 tokens each (about 13 000 in all).
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "text": f"{i:02d}" + "x" * 998}
        for i in range(40)
    ]
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        listed = _destinations(keys, own.base, groq.base, context_tokens=131072)
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=listed,
        ):
            client = _client()
            ids = _ids(client)
            history = _said_to(ids["Own AI"], history)

            # Act
            with translation.override("en"):
                _post(client, ids["Own AI"], "now", history, model_switched=True)
                _post(client, ids["Groq"], "now", history, model_switched=True)

    # Assert
    def kept(messages):
        return [c[:2] for r, c in _conversation(messages) if c != "now"]

    def notes(messages):
        return [m["content"] for m in messages[1:] if m["role"] == "system"]

    groq_kept = kept(groq.messages[0])
    assert (
        kept(own.messages[0]),
        groq_kept == [f"{i:02d}" for i in range(40 - len(groq_kept), 40)],
        len(groq_kept),
        notes(own.messages[0]),
        notes(groq.messages[0]),
    ) == (
        [f"{i:02d}" for i in range(40)],
        True,
        8,
        ["The user switched the AI model to Own AI; continue the conversation."],
        ["The user switched the AI model to Groq; continue the conversation."],
    )


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_what_was_said_to_an_in_house_ai_does_not_reach_an_outside_one(keys):
    # Arrange
    secret = "the mayor will resign"
    history = [
        {"role": "user", "text": "summarize the recording"},
        {"role": "assistant", "text": secret},
    ]
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        listed = _destinations(keys, own.base, groq.base, clearance="confidential")
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=listed,
        ):
            client = _client()
            ids = _ids(client)
            history = _said_to(ids["Own AI"], history, "confidential")

            # Act
            with translation.override("en"):
                _post(client, ids["Groq"], "go on", history, model_switched=True)
                _post(client, ids["Own AI"], "go on", history)

    # Assert
    received = [json.dumps(e.messages[0]) for e in (groq, own)]
    assert (
        [secret in text for text in received],
        [WITHHELD_NOTE in text for text in received],
        _conversation(groq.messages[0]),
    ) == ([False, True], [True, False], [("user", "go on")])


# EOF
