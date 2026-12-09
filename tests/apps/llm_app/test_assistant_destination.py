"""Hub assistant destination confirmation through its HTTP entry points."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse


@pytest.fixture
def inference_server():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, payload["model"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n')
            self.wfile.write(b"data: [DONE]\n\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", received
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("view_name", ["api_chat", "api_chat_stream"])
@override_settings(SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True)
def test_hub_uses_the_sdk_destination_only_after_confirmation(
    inference_server, monkeypatch, view_name
):
    # Arrange
    base, received = inference_server
    monkeypatch.setenv("SCITEX_APP_LLM_PROVIDER", "TSUBAME")
    monkeypatch.setenv("SCITEX_APP_LLM_MODEL", "qwen-test")
    monkeypatch.setenv("SCITEX_APP_LLM_API_BASE", base)
    client = Client()
    client.force_login(User.objects.create_user("assistant-destination-test"))
    disclosed = client.get(reverse("llm_app:api_current_model")).json()["destination"]
    url = reverse(f"llm_app:{view_name}")

    # Act
    stale = client.post(url, {"prompt": "reject me", "destination_id": "stale"},
                        content_type="application/json")
    accepted = client.post(url, {"prompt": "hello", "destination_id": disclosed["id"]},
                           content_type="application/json")
    if accepted.streaming:
        from asgiref.sync import async_to_sync

        async def read_stream():
            return b"".join([part async for part in accepted.streaming_content])

        async_to_sync(read_stream)()

    # Assert
    assert (stale.status_code, accepted.status_code, received) == (
        409, 200, [("/v1/chat/completions", "qwen-test")]
    )
