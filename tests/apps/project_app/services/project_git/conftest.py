"""Real repositories whose settings name harmless programs that leave a mark."""

from __future__ import annotations

import base64
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.test import override_settings

from apps.infra.gitea_app.models import GitAccount
from apps.infra.project_app.models import Project

HOOKS = (
    "commit-msg",
    "post-checkout",
    "post-commit",
    "post-index-change",
    "pre-commit",
    "pre-push",
    "prepare-commit-msg",
    "reference-transaction",
)


def git(folder, *args, **options):
    """Plain git with an identity, as a person in a terminal runs it."""
    named = ["-c", "user.name=Ada", "-c", "user.email=ada@example.org"]
    return subprocess.run(
        ["git", *named, *args], cwd=folder, capture_output=True, text=True, **options
    )


class Marks:
    """Programs that write down that they ran."""

    def __init__(self, folder: Path):
        self.programs = folder / "programs"
        self.seen_in = folder / "seen"
        self.programs.mkdir()
        self.seen_in.mkdir()

    def program(self, name: str) -> Path:
        path = self.programs / name
        path.write_text(
            f"#!/bin/sh\ntouch '{self.seen_in}/{name}'\ncat 2>/dev/null\nexit 0\n"
        )
        path.chmod(0o755)
        return path

    def seen(self) -> list[str]:
        """The programs that ran since the last time this was asked."""
        found = sorted(p.name for p in self.seen_in.iterdir())
        for path in self.seen_in.iterdir():
            path.unlink()
        return found


@pytest.fixture
def marks(tmp_path):
    return Marks(tmp_path)


@pytest.fixture
def make_project(tmp_path):
    def make(name="paper", where=tmp_path) -> Path:
        folder = Path(where) / name
        folder.mkdir(parents=True)
        git(folder, "init", "-q", "-b", "main")
        (folder / "a.txt").write_text("one\n")
        (folder / ".gitattributes").write_text(
            "*.txt filter=anyname diff=mine merge=drv\n"
        )
        git(folder, "add", "-A")
        assert git(folder, "commit", "-qm", "first").returncode == 0
        return folder

    return make


@pytest.fixture
def give_programs(marks, tmp_path):
    """Put every setting that names a program into a repository's own files."""

    def give(folder: Path, tag: str = "") -> None:
        def named(name):
            return marks.program(tag + name)

        included = tmp_path / f"{tag}included"
        included.write_text(f'[filter "anyname"]\n\tclean = {named("include-clean")}\n')
        hooks = tmp_path / f"{tag}hooks"
        hooks.mkdir()
        (folder / ".git/hooks").mkdir(exist_ok=True)
        for hook in HOOKS:
            shutil.copy(named(f"hook-{hook}"), hooks / hook)
            shutil.copy(named(f"own-hook-{hook}"), folder / ".git/hooks" / hook)
        with open(folder / ".git/config", "a") as config:
            config.write(
                f"""[core]
\tfsmonitor = {named("fsmonitor")}
\tpager = {named("pager")}
\teditor = {named("editor")}
\tsshCommand = {named("ssh")}
\thooksPath = {hooks}
[filter "anyname"]
\tclean = {named("clean")}
\tsmudge = {named("smudge")}
\trequired = true
[diff]
\texternal = {named("diff-external")}
[diff "mine"]
\ttextconv = {named("textconv")}
\tcommand = {named("diff-command")}
[merge "drv"]
\tdriver = {named("merge-driver")}
[credential]
\thelper = {named("credential")}
[gpg]
\tprogram = {named("gpg")}
[commit]
\tgpgSign = true
[include]
\tpath = {included}
[extensions]
\tworktreeConfig = true
"""
            )
        (folder / ".git/config.worktree").write_text(
            f"[core]\n\tfsmonitor = {named('worktree-fsmonitor')}\n"
        )

    return give


TOKEN = "a-token-for-the-tests"  # noqa: S105 - no real credential
BASIC = "Basic " + base64.b64encode(f"{TOKEN}:".encode()).decode()


@pytest.fixture
def listener():
    """An address that writes down what it is asked, and answers 404."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the name http.server calls
            seen.append((self.path, self.headers.get("Authorization")))
            self.send_error(404)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{server.server_port}", seen=seen)
    server.shutdown()
    server.server_close()


@pytest.fixture
def project(db, tmp_path, listener, make_project):
    """A project of Ada's, with files in the folder the Hub expects them in."""
    ada = User.objects.create_user("ada", email="ada@example.org")
    GitAccount.objects.create(user=ada, account_id=1)
    with override_settings(
        USER_DATA_ROOT=str(tmp_path / "users"),
        GITEA_URL=listener.url,
        SCITEX_HUB_GITEA_URL="https://git.example.org",
        GITEA_TOKEN=TOKEN,
    ):
        folder = make_project("paper", tmp_path / "users/ada/proj")
        row = Project(name="paper", slug="paper", owner=ada, gitea_repo_name="paper")
        Project.objects.bulk_create([row])  # without the repository on a server
        yield SimpleNamespace(row=row, folder=folder)


# EOF
