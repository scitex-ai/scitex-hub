"""Real local servers: a push service over https, and a keeper on a socket."""

from __future__ import annotations

import base64
import json
import os
import socketserver
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import http_ece
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.core.cache import cache

from apps.infra.push_app.services.keeper import LOCK
from tests.apps.public_app._smtp_server import _self_signed_context


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Browser:
    """The keys a browser keeps for its subscription."""

    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        point = self.key.public_key().public_bytes(
            Encoding.X962, PublicFormat.UncompressedPoint
        )
        self.keys = {"p256dh": b64url(point), "auth": b64url(self.auth)}

    def read(self, body: bytes) -> dict:
        return json.loads(
            http_ece.decrypt(body, private_key=self.key, auth_secret=self.auth)
        )


class PushService:
    """Answers each POST with the next of ``statuses`` (the last one repeats)."""

    def __init__(self):
        self.statuses = [201]
        self.received: list[tuple[str, dict, bytes]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["content-length"]))
                headers = {k.lower(): v for k, v in self.headers.items()}
                outer.received.append((self.path, headers, body))
                left = outer.statuses
                status = left.pop(0) if len(left) > 1 else left[0]
                self.send_response(status)
                if 300 <= status < 400:
                    self.send_header("Location", f"{outer.origin}/elsewhere")
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST

            def log_message(self, *args):
                """Quiet."""

        context, certificate = _self_signed_context()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.host = f"localhost:{self.server.server_address[1]}"
        self.origin = f"https://{self.host}"
        self._ca_before = os.environ.get("REQUESTS_CA_BUNDLE")
        os.environ["REQUESTS_CA_BUNDLE"] = str(certificate)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        if self._ca_before is None:
            os.environ.pop("REQUESTS_CA_BUNDLE", None)
        else:
            os.environ["REQUESTS_CA_BUNDLE"] = self._ca_before


class Keeper:
    """Speaks the keeper's wire format: one JSON line in, one out."""

    def __init__(self):
        self.answer: dict | None = {"ok": True, "grants": []}
        self.received: list[dict] = []
        self.locked_while_asked: list[bool] = []
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                outer.received.append(json.loads(self.rfile.readline()))
                outer.locked_while_asked.append(cache.get(LOCK) is not None)
                if outer.answer is not None:  # None: hang up without a word
                    self.wfile.write(json.dumps(outer.answer).encode() + b"\n")

        self.dir = tempfile.mkdtemp(prefix="kp-")
        self.path = os.path.join(self.dir, "keeper.sock")
        self.server = socketserver.ThreadingUnixStreamServer(self.path, Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def holds(self, *ids: str) -> None:
        self.answer = {
            "ok": True,
            "grants": [
                {"id": i, "name": "secret-name.gpg", "reason": "secret reason"}
                for i in ids
            ],
        }

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        os.unlink(self.path)
        os.rmdir(self.dir)
