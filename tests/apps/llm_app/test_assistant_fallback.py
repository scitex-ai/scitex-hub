"""An entry with a fallback: while its endpoint is down the fallback answers.

Real HTTP endpoints stand in for the providers (OpenAI-compatible servers on
localhost); a closed port and a server answering 503 stand in for a provider
that is down.
"""

import json
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import translation

from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream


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

    def __enter__(self):
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                endpoint.probes += 1
                endpoint.keys.append(self.headers.get("Authorization", ""))
                status = endpoint.models_status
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
def default_on(monkeypatch):
    def configure(base):
        monkeypatch.setenv("SCITEX_APP_LLM_PROVIDER", "Groq")
        monkeypatch.setenv("SCITEX_APP_LLM_MODEL", "gpt-oss-120b")
        monkeypatch.setenv("SCITEX_APP_LLM_API_BASE", base)
        monkeypatch.setenv("SCITEX_APP_LLM_API_KEY", "default-key")
        monkeypatch.setenv("SCITEX_HUB_OWN_API_KEY", "own-key")

    cache.clear()
    yield configure
    cache.clear()


def _own(base, *, fallback="default", key_file=""):
    key = (
        {"api_key_file": key_file}
        if key_file
        else {"api_key_env": "SCITEX_HUB_OWN_API_KEY"}
    )
    return [
        {
            "label": "Own AI",
            "provider": "OWN",
            "model": "own-model",
            "api_base": base,
            **key,
            "staff_only": True,
            "users": ["fallback-owner"],
            "default_for": ["fallback-owner"],
            "fallback": fallback,
        }
    ]


def _turns(client, prompts):
    listing = client.get(reverse("llm_app:api_current_model")).json()
    chosen = listing["destinations"][0]
    answers = []
    for prompt in prompts:
        events = _stream(
            client.post(
                reverse("llm_app:api_chat_stream"),
                {"prompt": prompt, "destination_id": chosen["id"]},
                content_type="application/json",
            )
        )
        answers.append(
            (
                "".join(e["text"] for e in events if e["type"] == "chunk"),
                [e["type"] for e in events if e["type"] == "error"],
            )
        )
    return chosen["label"], answers


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_DEFAULT_LABEL="GPT-OSS 120B · Groq",
)
def test_a_down_endpoint_is_probed_once_and_its_fallback_answers_with_a_note(
    default_on,
):
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own", 503) as own:
        default_on(groq.base)
        with override_settings(
            SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(_own(own.base))
        ):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))

            # Act
            with translation.override("en"):
                label, answers = _turns(client, ["first", "second"])

    # Assert
    note = "*Our own AI is resting, so GPT-OSS 120B · Groq answered.*\n\n"
    assert (label, answers, own.probes, own.chats, groq.chats) == (
        "Own AI",
        [(note + "from groq", []), (note + "from groq", [])],
        1,
        0,
        2,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_DEFAULT_LABEL="GPT-OSS 120B · Groq",
)
def test_an_unreachable_endpoint_falls_back_with_the_note_in_japanese(
    default_on, compiled_catalogs
):
    # Arrange
    with _Endpoint("Groq から") as groq:
        default_on(groq.base)
        destinations = json.dumps(_own(_closed_port_base()))
        with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=destinations):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))

            client.cookies["django_language"] = "ja"

            # Act
            _, answers = _turns(client, ["こんにちは"])

    # Assert
    assert answers == [
        (
            "*自前の AI が休止中のため、GPT-OSS 120B · Groq で回答しました。*\n\nGroq から",
            [],
        )
    ]


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_an_answering_endpoint_serves_its_own_turn(default_on):
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        default_on(groq.base)
        with override_settings(
            SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(_own(own.base))
        ):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))

            # Act
            with translation.override("en"):
                _, answers = _turns(client, ["hello"])

    # Assert
    assert (answers, own.chats, groq.chats) == ([("from own", [])], 1, 0)


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_an_entry_without_a_fallback_is_not_probed(default_on):
    # Arrange
    with _Endpoint("from groq") as groq, _Endpoint("from own", 503) as own:
        default_on(groq.base)
        destinations = json.dumps(_own(own.base, fallback=""))
        with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=destinations):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))

            # Act
            with translation.override("en"):
                _, answers = _turns(client, ["hello"])

    # Assert
    assert (answers, own.probes, own.chats) == ([("from own", [])], 0, 1)


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_DEFAULT_LABEL="GPT-OSS 120B · Groq",
    SCITEX_HUB_ASSISTANT_HEALTH_CACHE_SECONDS=0,
)
def test_a_key_file_rotated_in_place_is_used_and_a_refused_or_empty_key_falls_back(
    default_on, tmp_path
):
    # Arrange
    key_file = tmp_path / "own-key"
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        default_on(groq.base)
        destinations = json.dumps(_own(own.base, key_file=str(key_file)))
        with override_settings(
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(tmp_path),
            SCITEX_HUB_ASSISTANT_DESTINATIONS=destinations,
        ):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))

            # Act
            with translation.override("en"):
                key_file.write_text("window-1\n")
                own.accepted_key = "window-1"
                _, first = _turns(client, ["first window"])
                key_file.write_text("window-2\n")  # the next window's job rewrites it
                own.accepted_key = "window-2"
                _, second = _turns(client, ["second window"])
                own.accepted_key = "window-3"  # the file still holds window-2
                _, refused = _turns(client, ["key not yet rotated"])
                key_file.write_text("")  # emptied in place at the window's teardown
                _, emptied = _turns(client, ["between windows"])

    # Assert
    note = "*Our own AI is resting, so GPT-OSS 120B · Groq answered.*\n\n"
    assert (
        first,
        second,
        refused,
        emptied,
        own.chats,
        groq.chats,
        sorted(set(own.keys)),
    ) == (
        [("from own", [])],
        [("from own", [])],
        [(note + "from groq", [])],
        [(note + "from groq", [])],
        2,
        2,
        ["Bearer window-1", "Bearer window-2"],
    )


def _post(client, destination_id, prompt, history, **extra):
    return _stream(
        client.post(
            reverse("llm_app:api_chat_stream"),
            {
                "prompt": prompt,
                "destination_id": destination_id,
                "history": history,
                **extra,
            },
            content_type="application/json",
        )
    )


def _conversation(messages):
    return [(m["role"], m["content"]) for m in messages if m["role"] != "system"]


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_a_switched_model_gets_the_history_and_one_note(default_on):
    # Arrange
    history = [
        {"role": "user", "text": "earlier question"},
        {"role": "assistant", "text": "earlier answer"},
    ]
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        default_on(groq.base)
        destinations = json.dumps(_own(own.base, fallback=""))
        with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=destinations):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))
            own_id = client.get(reverse("llm_app:api_current_model")).json()[
                "destinations"
            ][0]["id"]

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
    SCITEX_HUB_ASSISTANT_HEALTH_CACHE_SECONDS=0,
)
def test_the_conversation_continues_across_a_fallback_and_back(default_on):
    # Arrange
    turns = [
        {"role": "user", "text": "first question"},
        {"role": "assistant", "text": "first answer"},
    ]
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        default_on(groq.base)
        with override_settings(
            SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(_own(own.base))
        ):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))
            own_id = client.get(reverse("llm_app:api_current_model")).json()[
                "destinations"
            ][0]["id"]

            # Act
            with translation.override("en"):
                _post(client, own_id, "on own", turns[:0])
                own.models_status = 503  # the serving window ends
                _post(client, own_id, "while own is down", turns)
                own.models_status = 200  # the next window is up
                _post(client, own_id, "own is back", turns * 2)

    # Assert
    assert (
        [_conversation(m) for m in own.messages],
        [_conversation(m) for m in groq.messages],
    ) == (
        [
            [("user", "on own")],
            [
                ("user", "first question"),
                ("assistant", "first answer"),
                ("user", "first question"),
                ("assistant", "first answer"),
                ("user", "own is back"),
            ],
        ],
        [
            [
                ("user", "first question"),
                ("assistant", "first answer"),
                ("user", "while own is down"),
            ]
        ],
    )


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_DEFAULT_LABEL="GPT-OSS 120B · Groq",
    SCITEX_HUB_ASSISTANT_HISTORY_TOKENS=3000,
)
def test_a_large_model_gets_the_whole_history_a_small_one_its_tail(default_on):
    # Arrange: 40 turns of about 334 tokens each (about 13 000 in all).
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "text": f"{i:02d}" + "x" * 998}
        for i in range(40)
    ]
    entry = _own("", fallback="")
    with _Endpoint("from groq") as groq, _Endpoint("from own") as own:
        default_on(groq.base)
        entry[0].update(api_base=own.base, context_tokens=131072)
        with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(entry)):
            client = Client()
            client.force_login(User.objects.create_user("fallback-owner"))
            listed = client.get(reverse("llm_app:api_current_model")).json()[
                "destinations"
            ]
            ids = {d["label"]: d["id"] for d in listed}

            # Act
            with translation.override("en"):
                _post(client, ids["Own AI"], "now", history, model_switched=True)
                _post(
                    client,
                    ids["GPT-OSS 120B · Groq"],
                    "now",
                    history,
                    model_switched=True,
                )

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
        [
            "The user switched the AI model to GPT-OSS 120B · Groq; "
            "continue the conversation."
        ],
    )


# EOF
