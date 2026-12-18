"""A real HTTP server on a Unix socket, standing in for a session's JupyterLab.

It records what reached it (method, path, headers) and answers 200 JSON with
a Set-Cookie header, so tests can check what the gateway forwards and what
it strips. It is a real server, not a patch of the code under test.
"""

from __future__ import annotations

import json
import os
import shutil
import socketserver
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path


# Redirects the tests ask for: a protocol-relative one the gateway must drop,
# and a same-origin relative one it must keep.
REDIRECTS = {
    "/redir//evil.example/x": "//evil.example/x",
    "/redir/lab/tree": "/lab/tree",
}


class _Handler(BaseHTTPRequestHandler):
    def _answer(self):
        if self.path in REDIRECTS:
            self.server.requests.append(
                {"method": self.command, "path": self.path, "headers": {}}
            )
            self.send_response(302)
            # Fixed targets only: the Location never echoes request input.
            self.send_header("Location", REDIRECTS[self.path])
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/slow/"):
            # /slow/<ms>/...: answer after <ms>, so requests overlap in flight.
            time.sleep(int(self.path.split("/")[2]) / 1000)
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        self.server.requests.append(
            {
                "method": self.command,
                "path": self.path,
                "headers": dict(self.headers.items()),
            }
        )
        body = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", "_xsrf=abc; Path=/")
        # JupyterLab sends its own CSP; the gateway must replace it.
        self.send_header("Content-Security-Policy", "frame-ancestors 'self'")
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = _answer

    def address_string(self):
        return "unix"

    def log_message(self, *args):
        return


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class UnixUpstream:
    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="uu", dir="/tmp"))
        run = self.root / "run"
        run.mkdir()
        self.socket_path = str(run / "jupyter.sock")
        self.server = _Server(self.socket_path, _Handler)
        self.server.requests = []
        os.chmod(self.socket_path, 0o600)  # the tests connect as the same uid
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def requests(self):
        return self.server.requests

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.root, ignore_errors=True)
