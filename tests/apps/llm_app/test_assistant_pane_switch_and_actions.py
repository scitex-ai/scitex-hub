"""The assistant pane: switch between listed AI destinations, and run app actions.

Real HTTP endpoints stand in for the AI providers (OpenAI-compatible
chat-completions servers on localhost); the actions module is a real one.
"""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.llm_app.assistant import destinations
from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    actions_for,
    is_safe_open_url,
    run_action,
)
from apps.infra.llm_app.assistant.turn import identity_line

TEST_ACTIONS = ("tests.apps.llm_app.assistant_test_actions",)


class _Provider:
    """A chat-completions server that answers from a script of replies."""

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
                provider.requests.append(
                    {
                        "path": self.path,
                        "auth": self.headers.get("Authorization", ""),
                        "agent": self.headers.get("User-Agent", ""),
                        "body": body,
                    }
                )
                reply = (
                    provider.replies.pop(0) if provider.replies else {"content": "done"}
                )
                self.send_response(200)
                self.end_headers()
                if body.get("stream"):
                    chunk = {
                        "choices": [{"delta": {"content": reply.get("content", "")}}]
                    }
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.write(b"data: [DONE]\n\n")
                else:
                    message = {"role": "assistant", **reply}
                    self.wfile.write(
                        json.dumps({"choices": [{"message": message}]}).encode()
                    )

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join()


def _stream(response) -> list[dict]:
    async def read():
        return b"".join([part async for part in response.streaming_content])

    events = []
    for line in async_to_sync(read)().decode().splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            events.append(json.loads(line[6:]))
    return events


class _Environ:
    """Set process environment variables for one test; restore them after."""

    def __init__(self):
        self.saved = {}

    def set(self, name, value):
        self.saved.setdefault(name, os.environ.get(name))
        os.environ[name] = value

    def restore(self):
        for name, value in self.saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@pytest.fixture
def environ():
    env = _Environ()
    yield env
    env.restore()


@pytest.fixture
def default_destination(environ):
    def configure(base, *, model="default-model"):
        environ.set("SCITEX_APP_LLM_PROVIDER", "Default")
        environ.set("SCITEX_APP_LLM_MODEL", model)
        environ.set("SCITEX_APP_LLM_API_BASE", base)
        environ.set("SCITEX_APP_LLM_API_KEY", "default-key")

    # It may receive unmarked material; without this line it gets public only.
    with override_settings(SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE="internal"):
        yield configure


def test_catalog_lists_the_default_then_valid_extras_only(environ, default_destination):
    # Arrange
    default_destination("http://127.0.0.1:9/v1")
    environ.set("SCITEX_HUB_TEST_API_KEY", "second-key")
    extras = [
        {
            "label": "Second",
            "provider": "P2",
            "model": "m2",
            "api_base": "http://127.0.0.1:8/v1",
            "api_key_env": "SCITEX_HUB_TEST_API_KEY",
            "tools": True,
        },
        {"provider": "Bad", "model": "m", "api_base": "ftp://x"},
        {
            "provider": "Leak",
            "model": "m",
            "api_base": "http://127.0.0.1:7/v1",
            "api_key_env": "DJANGO_SECRET_KEY",
        },
        {
            "provider": "Default",
            "model": "default-model",
            "api_base": "http://127.0.0.1:9/v1",
        },
    ]

    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(extras)):
        listed = destinations.catalog()

    # Assert
    assert [(e.label, e.model, e.tools, e.api_key()) for e in listed] == [
        ("Default · default-model", "default-model", False, "default-key"),
        ("Second", "m2", True, "second-key"),
    ]


def test_identity_comes_from_the_destination_used(default_destination):
    # Arrange
    default_destination("http://127.0.0.1:9/v1", model="qwen3")
    (entry,) = destinations.catalog()

    # Act
    line = identity_line(entry)

    # Assert
    assert "qwen3" in line and "Default" in line and "never claim" in line


def test_identity_names_the_agent_scitex_cloud_agent(default_destination):
    # Arrange
    default_destination("http://127.0.0.1:9/v1", model="qwen3")
    (entry,) = destinations.catalog()

    # Act
    line = identity_line(entry)

    # Assert
    assert line.startswith("You are SciTeX Cloud Agent.")


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_user_switches_destination_and_the_request_goes_there(
    environ, default_destination
):
    # Arrange
    with _Provider([]) as first, _Provider([{"content": "from second"}]) as second:
        default_destination(first.base)
        environ.set("SCITEX_HUB_SECOND_API_KEY", "second-key")
        extra = [
            {
                "label": "Second AI",
                "provider": "P2",
                "model": "m2",
                "api_base": second.base,
                "api_key_env": "SCITEX_HUB_SECOND_API_KEY",
            }
        ]
        with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(extra)):
            client = Client()
            client.force_login(User.objects.create_user("pane-switch-test"))
            listing = client.get(reverse("llm_app:api_current_model")).json()
            chosen = listing["destinations"][1]

            # Act
            response = client.post(
                reverse("llm_app:api_chat_stream"),
                {"prompt": "who are you?", "destination_id": chosen["id"]},
                content_type="application/json",
            )
            events = _stream(response)

    # Assert
    system = second.requests[0]["body"]["messages"][0]["content"]
    assert (
        [d["label"] for d in listing["destinations"]],
        listing["destination"]["id"] == listing["destinations"][0]["id"],
        "api_key_env" in json.dumps(listing),
        [e["text"] for e in events if e["type"] == "chunk"],
        first.requests,
        second.requests[0]["auth"],
        second.requests[0]["agent"].startswith("SciTeX-Hub-Assistant"),
        "Second AI" in system and "m2" in system,
    ) == (
        ["Default · default-model", "Second AI"],
        True,
        False,
        ["from second"],
        [],
        "Bearer second-key",
        True,
        True,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
    SCITEX_HUB_ASSISTANT_ACTION_MODULES=TEST_ACTIONS,
)
def test_assistant_runs_an_action_and_asks_the_pane_to_open_a_page(default_destination):
    # Arrange
    call = {
        "id": "c1",
        "type": "function",
        "function": {"name": "test_open_page", "arguments": "{}"},
    }
    replies = [{"content": None, "tool_calls": [call]}, {"content": "Opened."}]
    with _Provider(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(User.objects.create_user("pane-action-test"))
        destination = client.get(reverse("llm_app:api_current_model")).json()[
            "destination"
        ]

        # Act
        response = client.post(
            reverse("llm_app:api_chat_stream"),
            {"prompt": "open it", "destination_id": destination["id"]},
            content_type="application/json",
        )
        events = _stream(response)

    # Assert
    first, second = provider.requests
    tool_names = [
        t["function"]["name"]
        for t in first["body"]["tools"]
        # The Hub's own operations sit beside every page's (ADR-0005), and so
        # do the web's.
        if not t["function"]["name"].startswith(("hub_", "web_"))
    ]
    tool_reply = [m for m in second["body"]["messages"] if m["role"] == "tool"][-1]
    # No project is selected: the project-only actions are named, not dropped.
    (notice,) = [e for e in events if e["type"] == "unavailable"]
    assert (
        [
            (e["type"], e.get("name") or e.get("url") or e.get("text"))
            for e in events
            if e["type"] != "unavailable"
        ],
        events[0]["type"],
        [i["reason"] for i in notice["items"]],
        "Needs a project" in notice["items"][0]["tools"],
        tool_names,
        tool_reply["role"],
        tool_reply["tool_call_id"],
        json.loads(tool_reply["content"])["opened_for_user"],
        "do not tell the user to click" in first["body"]["messages"][0]["content"],
    ) == (
        [
            ("context_text", None),
            ("context_usage", None),
            ("tool_start", "Open the test page"),
            ("tool_end", "Open the test page"),
            ("open", "/apps/live-paper/?project=a/b"),
            # The second request also carries the tool's result.
            ("context_usage", None),
            ("chunk", "Opened."),
            ("done", None),
        ],
        "unavailable",
        ["no_project"],
        True,
        ["test_open_page", "test_echo"],
        "tool",
        "c1",
        "Live Paper",
        True,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(
    SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
    SCITEX_HUB_ASSISTANT_ACTION_MODULES=TEST_ACTIONS,
)
def test_no_tools_are_sent_to_a_destination_without_tool_support(default_destination):
    # Arrange
    with _Provider([{"content": "plain"}]) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(User.objects.create_user("pane-no-tools-test"))
        destination = client.get(reverse("llm_app:api_current_model")).json()[
            "destination"
        ]

        # Act
        events = _stream(
            client.post(
                reverse("llm_app:api_chat_stream"),
                {"prompt": "hi", "destination_id": destination["id"]},
                content_type="application/json",
            )
        )

    # Assert
    body = provider.requests[0]["body"]
    # The user is told, once, why the pane's actions are not available.
    assert ("tools" in body, body["stream"], [e["type"] for e in events]) == (
        False,
        True,
        ["unavailable", "context_text", "context_usage", "chunk", "done"],
    )


class _EditedByAll:
    """A project as the action list sees it: it says who may edit."""

    def can_edit(self, _user):
        return True


@override_settings(SCITEX_HUB_ASSISTANT_ACTION_MODULES=TEST_ACTIONS)
def test_project_actions_need_a_selected_project():
    # Arrange
    ctx = ActionContext(request=None, user=None, project=None)
    (project_only,) = [
        a
        for a in actions_for(ActionContext(None, None, project=_EditedByAll()))
        if a.name == "test_project_only"
    ]

    # Act
    offered = [a.name for a in actions_for(ctx) if a.package not in ("hub", "web")]
    refused = run_action(project_only, ctx, {})

    # Assert
    assert (offered, refused.data) == (
        ["test_open_page", "test_echo"],
        {"ok": False, "error": "No project is selected."},
    )


@pytest.mark.parametrize(
    "url, safe",
    [
        ("/apps/live-paper/?project=a/b", True),
        ("https://evil.example/apps/x", False),
        ("//evil.example/apps/x", False),
        ("/apps//evil", False),
        ("/accounts/delete/", False),
        ("/apps/x\nSet-Cookie: a", False),
    ],
)
def test_only_same_site_app_pages_are_opened(url, safe):
    # Arrange
    candidate = url

    # Act
    allowed = is_safe_open_url(candidate)

    # Assert
    assert allowed is safe


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_a_staff_only_destination_is_offered_and_sent_only_to_staff_and_test_users(
    tmp_path, default_destination
):
    # Arrange: a restricted endpoint whose key is a mounted file.
    keys = tmp_path / "secrets"
    keys.mkdir()
    (keys / "tsubame-api-key").write_text("file-key\n")
    with _Provider([]) as public, _Provider([{"content": "from tsubame"}]) as tsubame:
        default_destination(public.base)
        extra = [
            {
                "label": "TSUBAME（Qwen・検証用）",
                "provider": "TSUBAME",
                "model": "qwen-test",
                "api_base": tsubame.base,
                "api_key_file": str(keys / "tsubame-api-key"),
                "staff_only": True,
                "users": ["pane-tester"],
                "tools": True,
            },
            {
                "provider": "Outside",
                "model": "m",
                "api_base": tsubame.base,
                "api_key_file": str(tmp_path / "elsewhere.key"),
            },
        ]
        with override_settings(
            SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(extra),
            SCITEX_HUB_ASSISTANT_KEY_DIR=str(keys),
        ):
            labels = {}
            for name in ("pane-public", "pane-tester"):
                client = Client()
                client.force_login(User.objects.create_user(name))
                listing = client.get(reverse("llm_app:api_current_model")).json()
                labels[name] = [d["label"] for d in listing["destinations"]]
            restricted = listing["destinations"][1]["id"]
            # Staff (whose pages sit behind the staff sign-in checks) by user.
            staff = User.objects.create_user("pane-staff", is_staff=True)
            labels["pane-staff"] = [e.label for e in destinations.catalog(staff)]
            outsider = Client()
            outsider.force_login(User.objects.get(username="pane-public"))
            tester = Client()
            tester.force_login(User.objects.get(username="pane-tester"))

            # Act
            refused = outsider.post(
                reverse("llm_app:api_chat_stream"),
                {"prompt": "hi", "destination_id": restricted},
                content_type="application/json",
            )
            events = _stream(
                tester.post(
                    reverse("llm_app:api_chat_stream"),
                    {"prompt": "hi", "destination_id": restricted},
                    content_type="application/json",
                )
            )

    # Assert: hidden from others and refused when named; the key comes from
    # the file inside the key directory; a file outside it is not listed.
    assert (
        labels,
        refused.status_code,
        [e["text"] for e in events if e["type"] == "chunk"],
        tsubame.requests[0]["auth"],
        public.requests,
    ) == (
        {
            "pane-public": ["Default · default-model"],
            "pane-tester": ["Default · default-model", "TSUBAME（Qwen・検証用）"],
            "pane-staff": ["Default · default-model", "TSUBAME（Qwen・検証用）"],
        },
        409,
        ["from tsubame"],
        "Bearer file-key",
        [],
    )


@pytest.mark.django_db(transaction=True)
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_an_entry_can_be_one_users_default_and_no_one_elses(default_destination):
    # Arrange: a restricted entry that is the default for one named account.
    default_destination("http://127.0.0.1:9/v1")
    extra = [
        {
            "label": "TSUBAME",
            "provider": "TSUBAME",
            "model": "q",
            "api_base": "http://127.0.0.1:8/v1",
            "staff_only": True,
            "users": ["pane-owner"],
            "default_for": ["pane-owner"],
        }
    ]
    with override_settings(SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps(extra)):
        owner = Client()
        owner.force_login(User.objects.create_user("pane-owner"))
        other = Client()
        other.force_login(User.objects.create_user("pane-other"))

        # Act
        mine = owner.get(reverse("llm_app:api_current_model")).json()
        theirs = other.get(reverse("llm_app:api_current_model")).json()

    # Assert
    assert (
        mine["destination"]["id"] == mine["destinations"][0]["id"],
        [d["label"] for d in mine["destinations"]],
        theirs["destination"]["id"] == theirs["destinations"][0]["id"],
        [d["label"] for d in theirs["destinations"]],
    ) == (
        True,
        ["TSUBAME", "Default · default-model"],
        True,
        ["Default · default-model"],
    )
