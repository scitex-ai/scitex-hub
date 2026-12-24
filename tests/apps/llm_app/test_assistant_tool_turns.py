"""Turns that continue after an app action: provider limits, result size, errors.

Defect (dev rehearsal 2026-12-16): every turn needing a model call AFTER a tool
result ended with "The configured AI endpoint failed." on every Groq model.
The provider answered 429 "Rate limit reached ... tokens per minute (TPM):
Limit 8000, Used ..., Requested ..." (the reply budget counts too), and the
pane neither waited nor said why. Now the transport waits as the provider
asks (shrinking the reply budget to fit the limit), large tool results are
summarised before going back to the model, and a failure is one sentence in
the user's language with a Retry button.

Real pieces: the real test plugin (conftest ``demo_app``), real users and
projects, Django's test client, and a local HTTP server that answers like
Groq (status, error JSON, retry hint) standing in for the provider.
"""

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.llm_app.assistant.actions import compact_json
from apps.infra.llm_app.models import AssistantStep
from tests.apps.llm_app.test_assistant_app_operations import (
    DELETE,
    GENERATE,
    PACKAGE,
    _call,
    _user_project,
)
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import _stream

ALL_DEMO_OPERATIONS = tuple(
    f"{PACKAGE}.{op}"
    for op in ("figures.generate", "figures.delete", "reports.publish", "sources.find")
)


def _rate_limited(requested: int, wait: str = "0.2s") -> dict:
    message = (
        "Rate limit reached for model `openai/gpt-oss-20b` in organization "
        "`org_secretish` service tier `on_demand` on tokens per minute (TPM): "
        f"Limit 8000, Used 4100, Requested {requested}. Please try again in {wait}."
    )
    return {
        "status": 429,
        "body": {
            "error": {
                "message": message,
                "type": "tokens",
                "code": "rate_limit_exceeded",
            }
        },
    }


class _GroqLike:
    """Answers from a script: ``{"status", "body"}`` errors or assistant messages."""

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
                reply = (
                    provider.replies.pop(0) if provider.replies else {"content": "?"}
                )
                status = reply.get("status", 200)
                self.send_response(status)
                streamed = status == 200 and body.get("stream")
                self.send_header(
                    "Content-Type",
                    "text/event-stream" if streamed else "application/json",
                )
                for name, value in (reply.get("headers") or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                if status != 200:
                    self.wfile.write(json.dumps(reply["body"]).encode())
                    return
                if streamed:
                    delta = {"choices": [{"delta": {"content": reply["content"]}}]}
                    self.wfile.write(f"data: {json.dumps(delta)}\n\n".encode())
                    self.wfile.write(b"data: [DONE]\n\n")
                    return
                answer = {
                    "choices": [{"message": {"role": "assistant", **reply}}],
                    "usage": {"prompt_tokens": 4100, "completion_tokens": 60},
                }
                self.wfile.write(json.dumps(answer).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join()


def _turn(client, prompt, project_ref, **headers):
    destination = client.get(reverse("llm_app:api_current_model")).json()["destination"]
    return _stream(
        client.post(
            reverse("llm_app:api_chat_stream"),
            {
                "prompt": prompt,
                "destination_id": destination["id"],
                "context": {
                    "page": f"/apps/{PACKAGE}/?project={project_ref}",
                    "project_slug": project_ref,
                },
            },
            content_type="application/json",
            **headers,
        )
    )


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="turn after a tool result fails on the provider's per-minute token limit"
)
def test_the_round_after_a_tool_waits_out_the_providers_token_limit(
    demo_app, default_destination, caplog
):
    # Arrange: the round after the tool result is refused once, like Groq did.
    user, _project, root = _user_project(demo_app, "turn-limit")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        _rate_limited(requested=8100),
        {"content": "Figure ready."},
    ]
    with _GroqLike(replies) as provider, caplog.at_level(logging.WARNING):
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        events = _turn(client, "plot CPI", "turn-limit/survey")

    # Assert
    retried = provider.requests[2]
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert (
        [e["type"] for e in events if e["type"] in ("tool_end", "chunk", "error")],
        [e.get("text") for e in events if e["type"] == "chunk"],
        (root / "figures" / "fig-1.txt").exists(),
        retried["max_tokens"] < 2048,
        [m["role"] for m in retried["messages"]][-2:],
        "429" in logged and "rate_limit_exceeded" in logged,
        "org_secretish" in logged,
    ) == (
        ["tool_end", "chunk"],
        ["Figure ready."],
        True,
        True,
        ["tool", "system"],
        True,
        False,
    )


@pytest.mark.django_db(transaction=True)
@override_settings(LANGUAGE_CODE="en")
def test_a_provider_limit_that_persists_is_told_in_the_users_language(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange: the provider asks for a wait beyond the 90 s budget.
    user, _project, _root = _user_project(demo_app, "turn-ja")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        _rate_limited(requested=7000, wait="1m35s"),
    ]
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        # The footer's language switch sets this cookie (EnglishDefaultLanguageMiddleware).
        client.cookies["django_language"] = "ja"

        # Act
        events = _turn(client, "図を作って", "turn-ja/survey")

    # Assert
    (error,) = [e for e in events if e["type"] == "error"]
    said = "".join(e["text"] for e in events if e["type"] == "chunk")
    failed_round = AssistantStep.objects.filter(user=user, kind="model").last()
    assert (
        error["category"],
        error["retry"],
        error["retry_label"],
        "全員で共有する 1 分あたりの上限" in error["message"],
        "95" in error["message"],
        "configured AI endpoint" in error["message"],
        failed_round.status,
        # What the step made before is named, not lost with the error.
        "figures/fig-1.txt" in said,
    ) == ("rate_limited", True, "再試行", True, True, False, "rate_limited", True)


def test_a_large_tool_result_is_summarised_as_valid_json_within_budget():
    # Arrange: a public-statistics listing with 300 documents.
    payload = {
        "ok": True,
        "data": {
            "documents": [
                {
                    "title": f"静岡県 経済指標 第{i}号",
                    "url": f"https://example.org/{i}.pdf",
                }
                for i in range(300)
            ],
            "note": "x" * 5000,
        },
    }

    # Act
    text = compact_json(payload, 2400)
    parsed = json.loads(text)

    # Assert
    documents = parsed["data"]["documents"]
    # The newest item stays, with a count of those left out (not dropped silently).
    assert (
        len(text) <= 2400,
        parsed["ok"],
        any(isinstance(d, str) and "of 300 items not shown" in d for d in documents),
        documents[-1]["title"].endswith("第299号"),
        len(documents) < 300,
    ) == (True, True, True, True, True)


@pytest.mark.django_db(transaction=True)
def test_welcome_cards_come_from_the_apps_operations_in_the_users_language(
    demo_app, compiled_catalogs
):
    # Arrange: summaries are 「日本語。English」; the card takes the user's one.
    user, _project, _root = _user_project(demo_app, "turn-cards")
    client = Client()
    client.force_login(user)
    page = {
        "embed": "1",
        "ctx_path": f"/apps/{PACKAGE}/?project=turn-cards/survey",
        "ctx_title": "Demo",
    }

    # Act
    with override_settings(SCITEX_API_ENABLED_OPERATIONS=ALL_DEMO_OPERATIONS):
        english = client.get("/chat/", page).content.decode()
        client.cookies["django_language"] = "ja"
        japanese = client.get("/chat/", page).content.decode()

    # Assert
    # The title is the summary's first sentence when it is in the user's
    # language, else the operation's own name: never a later sentence.
    assert (
        "Sources: find" in english,
        "Find public data for a topic" in english,
        "公開データを探す" in english,
        "Please do this for the selected project: Sources: find" in english,
        "公開データを探す" in japanese,
        "選択中のプロジェクトで次を実行してください: 公開データを探す" in japanese,
        "Find public data" in japanese,
        "ここでできること" in japanese,
        "What can I do here?" in japanese,
    ) == (True, False, False, True, True, True, False, True, False)


@pytest.mark.django_db(transaction=True)
def test_welcome_cards_are_ranked_by_how_far_the_project_got(demo_app):
    # Arrange
    from apps.infra.llm_app.assistant.app_operations import operation_starters

    user, _project, _root = _user_project(demo_app, "turn-rank")
    page = f"/apps/{PACKAGE}/?project=turn-rank/survey"

    def first_cards():
        return [
            card["id"].rsplit(".", 1)[-1]
            for card in operation_starters(
                page, "en", user=user, project_ref="turn-rank/survey"
            )
        ]

    # Act
    with override_settings(SCITEX_API_ENABLED_OPERATIONS=ALL_DEMO_OPERATIONS):
        fresh = first_cards()
        AssistantStep.objects.create(
            user=user,
            turn_id="0" * 32,
            kind="action",
            name=GENERATE,
            status="ok",
            project_ref="turn-rank/survey",
        )
        drafted = first_cards()

    # Assert: nothing yet -> find first; a draft made -> publish first.
    assert (fresh[0], drafted[0], "delete" in fresh) == ("find", "publish", False)


@pytest.mark.django_db(transaction=True)
def test_the_panes_own_tokens_and_time_are_totalled_per_project(
    demo_app, default_destination
):
    # Arrange: one turn with a tool (two model rounds, one action).
    user, _project, _root = _user_project(demo_app, "turn-usage")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Done."},
    ]
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        _turn(client, "plot CPI", "turn-usage/survey")

    # Act
    answer = client.get(
        "/api/v1/hub/assistant-months/current", {"project": "turn-usage/survey"}
    )
    usage = answer.json()["data"]
    stranger = client.get(
        "/api/v1/hub/assistant-months/current", {"project": "someone/else"}
    )

    # Assert
    assert (
        answer.status_code,
        usage["turns"],
        usage["model"]["rounds"],
        usage["model"]["input_tokens"],
        usage["model"]["output_tokens"],
        usage["actions"]["runs"],
        list(usage["by_action"]),
        [
            (m["model"], m["provider"], m["rounds"], m["input_tokens"])
            for m in usage["by_model"]
        ],
        stranger.status_code,
    ) == (
        200,
        1,
        2,
        8200,
        120,
        1,
        [GENERATE],
        [("default-model", "Default", 2, 8200)],
        404,
    )


@pytest.mark.parametrize(
    "summary, title",
    [
        (
            "p.44 経済指標を一括で作る。One call for the whole 静岡県の経済指標 (p.44) "
            "article of an issue.",
            "p.44 経済指標を一括で作る",
        ),
        ("公開統計を探す。Find official public-statistics pages", "公開統計を探す"),
        ("Generate a figure. From the project data.", "Generate a figure"),
        ("Read data v1.2 of the project", "Read data v1.2 of the project"),
    ],
)
def test_a_step_is_named_by_its_summarys_first_sentence(summary, title):
    # Arrange
    from apps.infra.llm_app.assistant.app_operations import _first_sentence

    # Act
    short = _first_sentence(summary)

    # Assert
    assert short == title


@pytest.mark.django_db(transaction=True)
def test_a_finished_operation_names_package_operation_and_project(
    demo_app, default_destination
):
    # Arrange
    user, _project, _root = _user_project(demo_app, "turn-done")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Done."},
    ]
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        events = _turn(client, "plot CPI", "turn-done/survey")

    # Assert: what the pane passes on as scitex:assistant-step-done.
    (end,) = [e for e in events if e["type"] == "tool_end"]
    assert (
        end["status"],
        end["package"],
        end["operation"],
        end["project"],
    ) == ("ok", PACKAGE, "assistant-demo.figures.generate", "turn-done/survey")


@pytest.mark.django_db(transaction=True)
def test_an_app_page_offers_only_that_apps_own_steps(demo_app):
    # Arrange: generic actions (Writer-like) are configured too.
    from apps.infra.llm_app.assistant.actions import ActionContext, actions_for
    from apps.infra.llm_app.assistant.turn import actions_prompt

    user, project, _root = _user_project(demo_app, "turn-own")
    page = f"/apps/{PACKAGE}/?project=turn-own/survey"
    ctx = ActionContext(request=None, user=user, project=project, page=page)
    elsewhere = ActionContext(request=None, user=user, project=project, page="/apps/x/")

    # Act
    with override_settings(
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(
            "tests.apps.llm_app.assistant_test_actions",
        )
    ):
        offered = actions_for(ctx)
        on_app = [a.name for a in offered if a.package != "hub"]
        hub = [a for a in offered if a.package == "hub"]
        off_app = [a.name for a in actions_for(elsewhere)]
        prompt = actions_prompt(offered)

    # Assert
    assert (
        on_app,
        "test_echo" in off_app,
        "- Generate a figure from the project" in prompt,
        "Assistant Demo:" in prompt,
        # The Hub's own operations sit beside the app's, named as the Hub's.
        f"- {hub[0].app}: {hub[0].title}" in prompt,
        "Only run actions the user asked for or confirmed" in prompt,
        "unless the user asks how it works" in prompt,
    ) == ([GENERATE, DELETE], True, True, False, True, True, True)


@pytest.mark.django_db(transaction=True)
def test_the_agent_panel_ranks_by_the_project_it_names(demo_app):
    # Arrange: the panel frame sends the page path bare and the project apart.
    user, _project, _root = _user_project(demo_app, "turn-panel")
    AssistantStep.objects.create(
        user=user,
        turn_id="0" * 32,
        kind="action",
        name=GENERATE,
        status="ok",
        project_ref="turn-panel/survey",
    )
    client = Client()
    client.force_login(user)
    frame = {
        "embed": "1",
        "ctx_path": f"/apps/{PACKAGE}/",
        "ctx_title": "Demo",
        "project": "turn-panel/survey",
    }

    # Act
    with override_settings(SCITEX_API_ENABLED_OPERATIONS=ALL_DEMO_OPERATIONS):
        html = client.get("/chat/", frame).content.decode()

    # Assert: a draft exists, so publishing comes before finding.
    assert html.index("Reports: publish") < html.index("Sources: find")


@pytest.mark.django_db(transaction=True)
def test_the_apps_one_call_task_leads_until_the_project_has_its_result(demo_app):
    # Arrange: an app with a one-call "build" next to its single steps.
    from apps.infra.llm_app.assistant.app_operations import operation_starters

    user, _project, _root = _user_project(demo_app, "turn-task")
    page = f"/apps/{PACKAGE}/?project=turn-task/survey"
    enabled = (*ALL_DEMO_OPERATIONS, f"{PACKAGE}.issues.build")

    def first_card():
        return operation_starters(
            page, "ja", user=user, project_ref="turn-task/survey"
        )[0]["title"]

    # Act
    with override_settings(SCITEX_API_ENABLED_OPERATIONS=enabled):
        fresh = first_card()
        AssistantStep.objects.create(
            user=user,
            turn_id="1" * 32,
            kind="action",
            name=f"{PACKAGE.replace('-', '_')}_issues_build",
            status="ok",
            project_ref="turn-task/survey",
        )
        built = first_card()
    with override_settings(SCITEX_API_ENABLED_OPERATIONS=ALL_DEMO_OPERATIONS):
        not_served = [
            c["id"]
            for c in operation_starters(page, "ja", user=user, project_ref="x/y")
        ]

    # Assert: the task first on a fresh project; once built, publishing next;
    # an operation the Hub does not serve is never offered.
    assert (fresh, built, f"{PACKAGE}.issues.build" in not_served) == (
        "号を一括で作る",
        "レポートを公開する",
        False,
    )


@pytest.mark.parametrize(
    "data, link",
    [
        ({"url": "/apps/a/x/", "pdf": "/apps/a/x.pdf"}, "/apps/a/x/"),
        (
            {"draft": ".scitex/a/v1", "pdf": "/apps/a/v1/manuscript.pdf?project=o/p"},
            "/apps/a/v1/manuscript.pdf?project=o/p",
        ),
        ({"evidence_url": "/apps/a/v1/evidence/"}, "/apps/a/v1/evidence/"),
        ({"pdf": "https://elsewhere.example/x.pdf", "path": "/etc/passwd"}, ""),
        (["/apps/a/"], ""),
    ],
)
def test_a_result_names_its_same_site_page_or_file_as_the_steps_link(data, link):
    # Arrange
    from apps.infra.llm_app.assistant.app_operations import result_link

    # Act
    found = result_link(data)

    # Assert
    assert found == link


@pytest.mark.django_db(transaction=True)
def test_live_papers_cards_speak_the_users_language(compiled_catalogs):
    # Arrange: the Live Paper page, whose cards are its manifest actions.
    from django.contrib.auth.models import User

    client = Client()
    client.force_login(User.objects.create_user("lp-cards"))
    page = {"embed": "1", "ctx_path": "/apps/live-paper/", "ctx_title": "Live Paper"}

    # Act (the language a request activates is put back for later tests)
    from django.utils import translation

    with translation.override("en"):
        english = client.get("/chat/", page).content.decode()
        client.cookies["django_language"] = "ja"
        japanese = client.get("/chat/", page).content.decode()

    # Assert
    assert (
        "Read the paper" in english,
        "論文を読む" in japanese,
        "数値の出典をたどる" in japanese,
        "Read the paper" in japanese,
    ) == (True, True, True, False)


def _busy(retry_after: str | None = "0.1") -> dict:
    """Groq's answer at its requests-per-minute limit (no token numbers)."""
    return {
        "status": 429,
        "headers": {"retry-after": retry_after} if retry_after else {},
        "body": {
            "error": {
                "message": "Rate limit reached for requests per minute (RPM).",
                "type": "requests",
                "code": "rate_limit_exceeded",
            }
        },
    }


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="rehearsal 4: users pressed Retry on Groq's per-minute limit"
)
def test_a_busy_provider_is_waited_out_with_a_note_and_no_retry_button(
    demo_app, default_destination, compiled_catalogs
):
    # Arrange: refused twice (retry-after), then a tool call and an answer.
    user, _project, root = _user_project(demo_app, "turn-busy")
    replies = [
        _busy(),
        _busy(),
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Figure ready."},
    ]
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        client.cookies["django_language"] = "ja"

        # Act
        events = _turn(client, "図を作って", "turn-busy/survey")

    # Assert
    waits = [e for e in events if e["type"] == "waiting"]
    assert (
        len(waits),
        {w["text"] for w in waits},
        [e["type"] for e in events if e["type"] in ("tool_end", "chunk", "error")],
        (root / "figures" / "fig-1.txt").exists(),
        len(provider.requests),
    ) == (
        2,
        {"少しお待ちください（混み合っています）…"},
        ["tool_end", "chunk"],
        True,
        4,
    )


def test_a_streamed_answer_waits_out_a_busy_provider_too(environ):
    # Arrange: the text-only path (no tools), refused twice, then streamed.
    from apps.infra.llm_app.assistant import destinations, transport

    with _GroqLike([_busy(), _busy(), {"content": "こんにちは"}]) as provider:
        environ.set("SCITEX_APP_LLM_PROVIDER", "Busy")
        environ.set("SCITEX_APP_LLM_MODEL", "m")
        environ.set("SCITEX_APP_LLM_API_BASE", provider.base)
        environ.set("SCITEX_APP_LLM_API_KEY", "k")
        (entry,) = destinations.catalog()

        # Act
        events = list(transport.stream(entry, [{"role": "user", "content": "hi"}]))

    # Assert
    assert [e["type"] for e in events] == ["waiting", "waiting", "chunk", "done"]


@override_settings(SCITEX_HUB_ASSISTANT_RATE_LIMIT_WAIT_SECONDS=1)
def test_past_the_wait_budget_the_error_offers_retry(environ):
    # Arrange: no retry-after, so the backoff (2 s) is past a 1 s budget.
    from apps.infra.llm_app.assistant import destinations, transport

    with _GroqLike([_busy(None), {"content": "late"}]) as provider:
        environ.set("SCITEX_APP_LLM_PROVIDER", "Busy")
        environ.set("SCITEX_APP_LLM_MODEL", "m")
        environ.set("SCITEX_APP_LLM_API_BASE", provider.base)
        environ.set("SCITEX_APP_LLM_API_KEY", "k")
        (entry,) = destinations.catalog()

        # Act
        events = list(transport.stream(entry, [{"role": "user", "content": "hi"}]))

    # Assert
    assert (events, len(provider.requests)) == (
        [{"type": "error", "category": "rate_limited", "retry_after": None}],
        1,
    )


@pytest.mark.django_db(transaction=True)
def test_the_new_conversation_note_is_in_the_users_language(compiled_catalogs):
    # Arrange: the pane's page carries the translated sentence for chat-mode.ts.
    from django.contrib.auth.models import User
    from django.utils import translation

    client = Client()
    client.force_login(User.objects.create_user("note-reader"))
    page = {"embed": "1", "ctx_path": "/apps/live-paper/", "ctx_title": "Live Paper"}

    # Act (the language a request activates is put back for later tests)
    with translation.override("en"):
        english = client.get("/chat/", page).content.decode()
        client.cookies["django_language"] = "ja"
        japanese = client.get("/chat/", page).content.decode()

    # Assert
    assert (
        "The project changed, so a new conversation starts here." in english,
        "プロジェクトが変わったため、ここから新しい会話です" in japanese,
        "Switched the AI model to %(label)s (the conversation continues)." in english,
        "AI モデルを %(label)s に切り替えました（会話は続いています）" in japanese,
        "Earlier chat messages are excluded" in english + japanese,
    ) == (True, True, True, True, False)


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="rehearsal 5: after a build the 120B model answered in English with "
    "the page's other actions instead of what was produced"
)
def test_after_a_step_the_model_is_asked_for_what_it_produced_in_the_users_language(
    demo_app, default_destination
):
    # Arrange: the agent panel on the app page (Japanese UI); one step, then text.
    user, _project, _root = _user_project(demo_app, "turn-lang")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "図を作りました。"},
    ]
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)
        client.cookies["django_language"] = "ja"
        destination = client.get(reverse("llm_app:api_current_model")).json()[
            "destination"
        ]
        page = f"/apps/{PACKAGE}/?project=turn-lang/survey"

        # Act
        _stream(
            client.post(
                reverse("llm_app:api_chat_stream"),
                {
                    "prompt": "図を作って",
                    "destination_id": destination["id"],
                    "context": {
                        "ctx_path": page,
                        "ctx_title": "Demo",
                        "page": page,
                        "project_slug": "turn-lang/survey",
                    },
                },
                content_type="application/json",
            )
        )

    # Assert
    first_system = provider.requests[0]["messages"][0]["content"]
    after_step = provider.requests[1]["messages"][-1]
    assert (
        "Answer in Japanese" in first_system,
        "What the user can do on this page:" in first_system,
        after_step["role"],
        "Now answer the user in Japanese" in after_step["content"],
        "files, links and numbers" in after_step["content"],
    ) == (True, False, "system", True, True)


@pytest.mark.parametrize(
    "text, limit, expected",
    [
        ("短い説明。", 400, "短い説明。"),
        ("一文目。二文目。三文目はとても長い", 10, "一文目。二文目。"),
        ("First sentence. Second one is long", 20, "First sentence."),
        ("x" * 50, 20, "x" * 20 + "…"),
    ],
)
def test_a_tools_description_is_cut_to_whole_sentences_within_the_budget(
    text, limit, expected
):
    # Arrange
    from apps.infra.llm_app.assistant.app_operations import brief

    # Act
    cut = brief(text, limit)

    # Assert
    assert cut == expected


@pytest.mark.django_db(transaction=True)
@pytest.mark.guards(
    defect="rehearsal 5: each pane round asked Groq for ~7k tokens (5k in + a "
    "2048 reply budget), so a 3-round turn waited 60 s on the per-minute limit"
)
@override_settings(SCITEX_HUB_ASSISTANT_TOOL_DESCRIPTION_CHARS=30)
def test_each_round_sends_short_tool_descriptions_and_a_small_reply_budget(
    demo_app, default_destination
):
    # Arrange
    user, _project, _root = _user_project(demo_app, "turn-budget")
    replies = [
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Done."},
    ]
    with _GroqLike(replies) as provider:
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        _turn(client, "plot CPI", "turn-budget/survey")

    # Assert
    first = provider.requests[0]
    # A tool's text is "<app>: <title>. <description>"; the description is cut.
    descriptions = [
        t["function"]["description"].split(". ", 1)[-1] for t in first["tools"]
    ]
    assert (
        {r["max_tokens"] for r in provider.requests},
        max(len(d) for d in descriptions) <= 31,
    ) == ({1000}, True)


@pytest.mark.parametrize(
    "summary, language, title",
    [
        ("公開統計を探す。Find official pages for a topic.", "ja", "公開統計を探す"),
        ("公開統計を探す。Find official pages for a topic.", "en", "Sources: find"),
        (
            "Article status. Quick and read-only: call it once per question.",
            "en",
            "Article status",
        ),
        ("Article status. Quick and read-only: call it once.", "ja", "Sources: find"),
        ("", "en", "Sources: find"),
    ],
)
def test_a_card_is_titled_by_the_first_sentence_or_the_operations_name(
    summary, language, title
):
    # Arrange: the operation behind the card is sources.find.
    from types import SimpleNamespace

    from apps.infra.llm_app.assistant.app_operations import (
        localized_title,
        operation_name,
    )

    op = SimpleNamespace(resource="sources", verb="find")

    # Act
    chosen = localized_title(summary, language, fallback=operation_name(op))

    # Assert
    assert chosen == title


def test_the_addresses_a_step_returned_are_listed_once():
    # Arrange
    from apps.infra.llm_app.assistant.turn import returned_urls

    data = {
        "pdf": "/apps/seri/v1/manuscript.pdf?project=a%2Fb",
        "sources": [
            {"url": "https://www.e-stat.go.jp/x"},
            {"url": "https://www.e-stat.go.jp/x"},
        ],
        "note": "see https://example.org/ for more",
        "n": 3,
    }

    # Act
    urls = returned_urls(data)

    # Assert
    assert urls == [
        "/apps/seri/v1/manuscript.pdf?project=a%2Fb",
        "https://www.e-stat.go.jp/x",
    ]


@pytest.mark.django_db(transaction=True)
def test_a_round_that_waited_on_the_providers_limit_logs_its_tokens(
    demo_app, default_destination, caplog
):
    # Arrange: refused once (retry-after), then answered.
    user, _project, _root = _user_project(demo_app, "turn-waitlog")
    replies = [
        _busy(),
        {"content": None, "tool_calls": [_call("c1", GENERATE, {"title": "CPI"})]},
        {"content": "Done."},
    ]
    with _GroqLike(replies) as provider, caplog.at_level(
        logging.INFO, logger="apps.infra.llm_app"
    ):
        default_destination(provider.base)
        client = Client()
        client.force_login(user)

        # Act
        _turn(client, "plot CPI", "turn-waitlog/survey")

    # Assert
    logged = [
        r.getMessage() for r in caplog.records if "per-minute limit" in r.getMessage()
    ]
    assert (len(logged), "tokens in=4100 out=60" in logged[0] if logged else False) == (
        1,
        True,
    )


def test_the_rules_say_to_call_an_action_that_needs_confirming_at_once():
    # Arrange: rehearsal 7 - asked to publish, the model asked 「公開しますか？」 in
    # text instead of calling the tool, so no Confirm button appeared.
    from apps.infra.llm_app.assistant.turn import ACTION_RULES

    # Act
    rules = " ".join(ACTION_RULES)

    # Assert
    assert (
        "call its tool at once" in rules,
        "Do not ask for a yes in text" in rules,
    ) == (True, True)
