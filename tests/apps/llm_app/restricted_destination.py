"""Helpers for the restricted AI destination tests: real server, users, requests.

``provider`` is a local OpenAI-compatible HTTP server; the turn goes through
the Hub's URLconf, and a browser that leaves is a real ASGI disconnect.
"""

import asyncio
import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

from django.apps import apps
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.llm_app.assistant import destinations

MODEL = "restricted-model"


def turn_records():
    """The turn records, oldest first."""
    return apps.get_model("llm_app", "AssistantTurnRecord").objects.order_by("pk")


def approvals():
    return apps.get_model("llm_app", "AssistantDestinationApproval").objects


@contextmanager
def destination(base: str, **flags):
    """The deployment lists one more destination at *base*, with *flags*."""
    entry = {"label": "Restricted", "provider": "Campus", "model": MODEL}
    entry |= {"api_base": base, "tools": True, **flags}
    with override_settings(
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
        SCITEX_HUB_ASSISTANT_DESTINATIONS=json.dumps([entry]),
    ):
        yield destinations._entry(entry).id


def signed_in(user) -> Client:
    client = Client()
    client.force_login(user)
    return client


def body(destination_id: str, prompt: str = "hello", **extra) -> dict:
    return {
        "prompt": prompt,
        "destination_id": destination_id,
        "record_notice_shown": True,
        **extra,
    }


def post(client, destination_id, prompt="hello", *, stream=True, **extra):
    name = "api_chat_stream" if stream else "api_chat"
    return client.post(
        reverse(f"llm_app:{name}"),
        body(destination_id, prompt, **extra),
        content_type="application/json",
    )


def listed(client) -> list[str]:
    """The labels of the destinations the pane offers this user."""
    answer = client.get(reverse("llm_app:api_current_model")).json()
    return [row["label"] for row in answer.get("destinations", [])]


def approve(user, destination_id: str, **fields):
    """A complete approval, given by a reviewer."""
    approval = approvals().create(
        user=user,
        destination_id=destination_id,
        destination_label="Restricted",
        nationality_confirmed=True,
        residence_confirmed=True,
        not_specific_category_confirmed=True,
    )
    reviewer = User.objects.create_user(f"reviewer-of-{user.username}")
    approval.approve(reviewer)
    if fields:
        approvals().filter(pk=approval.pk).update(**fields)
    return approval


class HeldProvider:
    """Answers ``status`` / ``reply``; ``hold`` waits before the answer ends.

    A streamed request gets one chunk first. ``on_request`` is called with the
    request's body before anything is answered.
    """

    def __init__(self, reply="held reply", *, status=200, hold=False, on_request=None):
        self.reply, self.status, self.on_request = reply, status, on_request
        self.error = {"error": {"message": "broken"}}
        self.requests, self.arrived, self.release = [], Event(), Event()
        if not hold:
            self.release.set()

    def __enter__(self):
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                provider.requests.append(sent)
                if provider.on_request is not None:
                    provider.on_request(sent)
                self.send_response(provider.status)
                self.end_headers()
                if provider.status != 200:
                    self.wfile.write(json.dumps(provider.error).encode())
                    return
                if sent.get("stream"):
                    delta = {"choices": [{"delta": {"content": provider.reply}}]}
                    self.wfile.write(f"data: {json.dumps(delta)}\n\n".encode())
                    self.wfile.flush()
                provider.arrived.set()
                provider.release.wait(20)
                if sent.get("stream"):
                    self.wfile.write(b"data: [DONE]\n\n")
                else:
                    message = {"role": "assistant", "content": provider.reply}
                    answer = {"choices": [{"message": message}]}
                    self.wfile.write(json.dumps(answer).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"
        return self

    def __exit__(self, *exc):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


async def leave_mid_turn(client, destination_id, provider, *, seen: bytes = b""):
    """Send a turn over ASGI and disconnect while the provider still answers.

    ``seen``: leave only once these bytes reached the browser. After the
    disconnect the provider finishes, and its late answer gets time to land.
    """
    from asgiref.testing import ApplicationCommunicator
    from django.core.handlers.asgi import ASGIHandler

    path = reverse("llm_app:api_chat_stream")
    payload = json.dumps(body(destination_id)).encode()
    csrf = "a" * 32
    cookies = "; ".join(f"{k}={m.value}" for k, m in client.cookies.items())
    headers = {
        "host": "testserver",
        "content-type": "application/json",
        "content-length": str(len(payload)),
        "cookie": f"{cookies}; csrftoken={csrf}",
        "x-csrftoken": csrf,
    }
    app = ApplicationCommunicator(
        ASGIHandler(),
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1234),
        },
    )
    await app.send_input({"type": "http.request", "body": payload})
    start = await app.receive_output(30)
    assert start["status"] == 200, start
    received = b""
    while seen not in received:
        received += (await app.receive_output(30)).get("body", b"")
    assert await asyncio.to_thread(provider.arrived.wait, 20)
    await app.send_input({"type": "http.disconnect"})
    await app.wait(20)
    provider.release.set()
    await asyncio.sleep(1.5)


@contextmanager
def without_table(model_name: str):
    """The model's table is really not there; it is put back afterwards."""
    from django.db import connection

    table = apps.get_model("llm_app", model_name)._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(f'ALTER TABLE "{table}" RENAME TO "{table}_away"')
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f'ALTER TABLE "{table}_away" RENAME TO "{table}"')


# EOF
