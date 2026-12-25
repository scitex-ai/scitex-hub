"""A real HTTP server standing in for Gitea's admin API (tests only).

The hub's Gitea boundary is HTTP, so tests exercise it over HTTP instead of
patching the client: requests are recorded, answers are configured per test.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit


class FakeGitea:
    def __init__(self):
        self.requests: list[tuple[str, str, dict]] = []
        self.delete_status = 204
        self.users: list[dict] = []
        self.accounts: dict[str, int] = {}  # name -> id
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep test output clean
                pass

            def _reply(self, status, body=None):
                payload = json.dumps(body if body is not None else {}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_DELETE(self):
                parts = urlsplit(self.path)
                fake.requests.append(
                    ("DELETE", unquote(parts.path), parse_qs(parts.query))
                )
                status = fake.delete_status
                body = {"message": "user does not exist"} if status == 404 else {}
                if status >= 500:
                    body = {"message": "internal error"}
                self._reply(status, body)

            def do_GET(self):
                parts = urlsplit(self.path)
                query = parse_qs(parts.query)
                fake.requests.append(("GET", unquote(parts.path), query))
                if parts.path == "/api/v1/admin/users":
                    page = int(query.get("page", ["1"])[0])
                    limit = int(query.get("limit", ["50"])[0])
                    start = (page - 1) * limit
                    self._reply(200, fake.users[start : start + limit])
                elif (name := unquote(parts.path).rpartition("/")[2]) in fake.accounts:
                    account = {"id": fake.accounts[name], "login": name}
                    self._reply(200, {**account, "is_admin": False})
                else:
                    self._reply(404, {"message": "not found"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()

    def deletes(self) -> list[tuple[str, dict]]:
        return [(path, q) for method, path, q in self.requests if method == "DELETE"]
