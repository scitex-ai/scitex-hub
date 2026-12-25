"""A small Git server for tests: real HTTP, everything in memory, as Gitea answers.

``accounts`` and ``repositories`` are what it holds; ``changes`` what was asked to
change. ``trouble`` makes the next matching requests fail: ``[method, words in the
path, "error" | "silent", times]``. ``slow_to_make`` answers nothing to a request
for a new repository or account, and makes it all the same.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

LONG_AGO = "2026-01-01T00:00:00Z"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class GitServer:
    def __init__(self):
        self.accounts: dict[str, dict] = {}
        self.repositories: dict[tuple[str, str], dict] = {}
        self.keys: dict[str, list] = {}
        self.members: dict[str, list] = {}
        self.changes: list[tuple[str, str]] = []
        self.trouble: list[list] = []
        self.slow_to_make = False
        self._ids = 100
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def serve(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                path = unquote(urlsplit(self.path).path).removeprefix("/api/v1")
                outcome = outer._answer(self.command, path, json.loads(body or b"{}"))
                if outcome is None:  # as a request that takes too long: no answer
                    self.close_connection = True
                    return
                code, said = outcome
                data = b"" if code == 204 else json.dumps(said).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = serve  # noqa: N815

            def log_message(self, *args):
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._http.server_port}"

    def __enter__(self):
        threading.Thread(target=self._http.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self._http.shutdown()
        self._http.server_close()

    def _id(self) -> int:
        self._ids += 1
        return self._ids

    def account(self, name, email="", admin=False, created=LONG_AGO) -> dict:
        self.accounts[name.lower()] = {
            "id": self._id(),
            "login": name,
            "email": email,
            "is_admin": admin,
            "created": created,
        }
        return self.accounts[name.lower()]

    def repository(
        self, owner, name, created=LONG_AGO, commits=3, private=True
    ) -> dict:
        self.repositories[owner.lower(), name.lower()] = {
            "id": self._id(),
            "name": name,
            "full_name": f"{owner}/{name}",
            "private": private,
            "empty": commits == 0,
            "created_at": created,
            "html_url": f"{self.url}/{owner}/{name}",
            "clone_url": f"{self.url}/{owner}/{name}.git",
            "ssh_url": "",
            "commits": commits,
        }
        return self.repositories[owner.lower(), name.lower()]

    def _failing(self, method, path):
        for fault in self.trouble:
            if fault[0] == method and fault[1] in path and fault[3] > 0:
                fault[3] -= 1
                return fault[2]
        return None

    def _answer(self, method, path, body):
        """``(status, body)``, or ``None`` for no answer at all."""
        fault = self._failing(method, path)
        if fault:
            return None if fault == "silent" else (500, {"message": "try later"})
        if method != "GET":
            self.changes.append((method, path))
        parts = path.strip("/").lower().split("/")
        missing = (404, {"message": "not found"})
        match [method, *parts]:
            case ["GET", "users", name]:
                found = self.accounts.get(name)
                return (200, found) if found else missing
            case ["GET", "admin", "users"]:
                return 200, list(self.accounts.values())
            case ["POST", "admin", "users"]:
                if body["username"].lower() in self.accounts:
                    return 422, {"message": "user already exists"}
                made = self.account(body["username"], body["email"], created=_now())
                return None if self.slow_to_make else (201, made)
            case ["DELETE", "admin", "users", name]:
                if self.accounts.pop(name, None) is None:
                    return missing
                for key in [k for k in self.repositories if k[0] == name]:
                    del self.repositories[key]
                return 204, {}
            case ["POST", "admin", "users", name, "repos"]:
                if (name, body["name"].lower()) in self.repositories:
                    return 409, {"message": "the repository exists already"}
                owner = self.accounts[name]["login"]
                made = self.repository(owner, body["name"], _now(), 1, body["private"])
                return None if self.slow_to_make else (201, made)
            case ["GET", "users", name, "repos"]:
                return 200, [r for (o, _), r in self.repositories.items() if o == name]
            case ["GET", "users", name, "keys"]:
                return 200, self.keys.get(name, [])
            case ["POST", "admin", "users", name, "keys"]:
                self.keys.setdefault(name, []).append({"id": self._id(), **body})
                return 201, self.keys[name][-1]
            case ["GET", "repos", owner, name, "commits"]:
                found = self.repositories.get((owner, name))
                return (200, [{}] * min(found["commits"], 2)) if found else missing
            case ["GET", "repos", owner, name]:
                found = self.repositories.get((owner, name))
                return (200, found) if found else missing
            case ["DELETE", "repos", owner, name]:
                gone = self.repositories.pop((owner, name), None)
                return (204, {}) if gone else missing
            case ["GET", "orgs", org, "members"]:
                return 200, [self.accounts[m] for m in self.members.get(org, [])]
            case ["GET", "orgs", org]:
                return 200, {"username": org}
        return missing


# EOF
