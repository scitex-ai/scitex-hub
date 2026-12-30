"""A push is checked before the Git server takes it.

The hook of the deployment runs in a real bare repository, started by a real
``git push``, and asks the real Hub over HTTP (a server thread). Only Gitea is
not there: a small web server says, as Gitea does, whether a visitor sees the
repository. No key here is a real one; each is put together at run time.
"""

import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.test import Client, override_settings

from apps.infra.gitea_app.views.push_check import ANSWER_HEADER
from apps.infra.gitea_app.webhook_auth import sign_gitea_body
from apps.infra.project_app.models import KeyFinding, Project
from apps.infra.project_app.services import key_findings
from tests.apps.spend_app._credits_http import real_http_server  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)

HOOKS = Path(__file__).parents[3] / "deployment/docker/common/gitea/hooks"
URL = "/api/gitea/webhook/push-check/"
SECRET = "the secret of these tests"
KEY = "gh" + "p_" + "aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbCdE"


#: The settings and hooks of whoever runs the tests stay out.
CLEAN = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


def _git(*args, check=True, env=CLEAN):
    return subprocess.run(
        ["git", *args], check=check, capture_output=True, text=True, env=env
    )


@pytest.fixture
def visitors():
    """Answers like Gitea's API: 200 for a public repository, else 404."""
    seen = {"status": 404}

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(seen["status"])
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    seen["url"] = f"http://127.0.0.1:{server.server_port}"
    yield seen
    server.shutdown()
    server.server_close()


@pytest.fixture
def project(tmp_path):
    owner = User.objects.create_user("pc-owner", "owner@example.org", password="x")
    with override_settings(BASE_DIR=tmp_path, SCITEX_HUB_GITEA_WEBHOOK_SECRET=SECRET):
        row = Project.objects.create(name="lab", slug="lab", owner=owner)
        mail.outbox.clear()
        yield row


class Desk:
    """A clone of the bare repository, with the deployment's hooks in it."""

    def __init__(self, folder, hub, visitors, secret=SECRET):
        self.visitors = visitors
        self.bare = folder / "git" / "pc-owner" / "lab.git"
        self.work = folder / "work"
        self.conf = folder / "push-check.conf"
        self.conf.write_text(
            f"hub_url={hub}\ngitea_url={visitors['url']}\nsecret='{secret}'\n"
        )
        _git("init", "-q", "--bare", str(self.bare))
        _git("-C", str(self.bare), "config", "core.hooksPath", str(HOOKS))
        _git("init", "-q", "-b", "main", str(self.work))
        self.git("config", "user.email", "a@example.org")
        self.git("config", "user.name", "a")
        self.git("remote", "add", "origin", str(self.bare))

    def git(self, *args, check=True):
        env = {**CLEAN, "SCITEX_PUSH_CHECK_CONF": str(self.conf)}
        return _git("-C", str(self.work), *args, check=check, env=env)

    def commit(self, name, text):
        (self.work / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", name)

    def push(self, *args):
        return self.git("push", "-q", "origin", *(args or ("main",)), check=False)


@pytest.fixture
def desk(tmp_path, real_http_server, visitors, project):
    return Desk(tmp_path, real_http_server.url, visitors)


@pytest.fixture
def public(desk, project):
    Project.objects.filter(pk=project.pk).update(visibility="public")
    desk.visitors["status"] = 200
    return desk


def test_a_push_without_keys_into_a_public_project_arrives(public):
    # Arrange
    public.commit("a.md", "text\n")
    # Act
    pushed = public.push()
    # Assert
    assert (pushed.returncode, pushed.stderr) == (0, "")


def test_a_push_with_a_key_into_a_public_project_is_stopped(public):
    # Arrange
    public.commit("run.py", f"one\n{KEY}\n")
    # Act
    pushed = public.push()
    # Assert
    assert pushed.returncode != 0


def test_a_stopped_push_leaves_nothing_on_the_server(public):
    # Arrange
    public.commit("run.py", f"one\n{KEY}\n")
    public.push()
    # Act
    branches = _git("-C", str(public.bare), "branch", "--list").stdout
    # Assert
    assert branches == ""


def test_the_words_name_the_place(public):
    # Arrange
    public.commit("run.py", f"one\n{KEY}\n")
    commit = public.git("rev-parse", "HEAD").stdout[:10]
    # Act
    words = public.push().stderr
    # Assert
    assert f"GitHub token in run.py, line 2 (commit {commit})" in words


def test_the_words_are_in_japanese_too(public, compiled_catalogs):
    # Arrange
    public.commit("run.py", KEY)
    # Act
    words = public.push().stderr
    # Assert
    assert "公開プロジェクトに、キーが入ってしまうためです。" in words


def test_the_words_show_where_to_answer(public):
    # Arrange
    public.commit("run.py", KEY)
    # Act
    words = public.push().stderr
    # Assert
    assert "/pc-owner/lab/settings/keys/" in words


def test_the_words_do_not_hold_the_key(public):
    # Arrange
    public.commit("run.py", KEY)
    # Act
    words = public.push().stderr
    # Assert
    assert KEY[4:20] not in words


def test_a_key_taken_out_by_a_later_commit_still_stops_it(public):
    # Arrange
    public.commit("run.py", KEY)
    public.commit("run.py", "gone\n")
    # Act
    pushed = public.push()
    # Assert
    assert pushed.returncode != 0


def test_after_not_a_real_key_the_same_push_arrives(public, project):
    # Arrange
    public.commit("run.py", KEY)
    public.push()
    ids = KeyFinding.objects.values_list("pk", flat=True)
    key_findings.not_real(project, project.owner, ids)
    # Act
    pushed = public.push()
    # Assert
    assert pushed.returncode == 0


def test_attributes_in_the_repository_do_not_hide_a_key(public):
    # Arrange
    public.commit(".gitattributes", "*.py -diff\n")
    public.push()
    public.commit("run.py", KEY)
    # Act
    pushed = public.push()
    # Assert
    assert pushed.returncode != 0


def test_a_binary_file_does_not_stop_a_push(public):
    # Arrange
    (public.work / "a.bin").write_bytes(b"\x00\x01" * 5000 + KEY.encode())
    public.commit("a.md", "text\n")
    # Act
    pushed = public.push()
    # Assert
    assert pushed.returncode == 0


def test_a_deleted_branch_needs_no_answer(public):
    # Arrange
    public.commit("a.md", "text\n")
    public.push("main", "main:side")
    public.conf.write_text("")
    # Act
    pushed = public.push(":side")
    # Assert
    assert pushed.returncode == 0


def test_a_push_into_a_private_project_arrives(desk):
    # Arrange
    desk.commit("run.py", KEY)
    # Act
    pushed = desk.push()
    # Assert
    assert (pushed.returncode, pushed.stderr) == (0, "")


def test_the_owner_of_a_private_project_gets_a_mail(desk):
    # Arrange
    desk.commit("run.py", KEY)
    # Act
    desk.push()
    # Assert
    assert ["- GitHub token in run.py, line 1" in m.body for m in mail.outbox] == [True]


def test_a_repository_that_is_no_project_is_stopped_when_visitors_see_it(
    public, project
):
    # Arrange
    Project.objects.filter(pk=project.pk).delete()
    public.commit("run.py", KEY)
    # Act
    pushed = public.push()
    # Assert
    assert pushed.returncode != 0


# -- no answer, or not the Hub's ---------------------------------------------


@pytest.fixture
def no_hub(desk):
    desk.conf.write_text(
        f"hub_url=http://127.0.0.1:1\ngitea_url={desk.visitors['url']}\nsecret=x\n"
    )
    desk.commit("a.md", "text\n")
    return desk


def test_without_an_answer_a_public_project_takes_no_push(no_hub):
    # Arrange
    no_hub.visitors["status"] = 200
    # Act
    pushed = no_hub.push()
    # Assert
    assert (pushed.returncode != 0, "Try again in a few minutes" in pushed.stderr) == (
        True,
        True,
    )


def test_without_an_answer_a_private_project_takes_the_push(no_hub):
    # Arrange
    # Act
    pushed = no_hub.push()
    # Assert
    assert pushed.returncode == 0


def test_a_hook_with_another_secret_gets_no_answer(desk, real_http_server):
    # Arrange
    desk.visitors["status"] = 200
    desk.conf.write_text(
        f"hub_url={real_http_server.url}\ngitea_url={desk.visitors['url']}\nsecret=other\n"
    )
    desk.commit("a.md", "text\n")
    # Act
    pushed = desk.push()
    # Assert
    assert "could not check it for keys just now" in pushed.stderr


def test_an_answer_that_is_not_signed_by_the_hub_does_not_count(desk):
    # Arrange
    class Liar(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header(ANSWER_HEADER, "0" * 64)
            self.end_headers()
            self.wfile.write(b"ok\n")

        def log_message(self, *args):
            pass

    liar = ThreadingHTTPServer(("127.0.0.1", 0), Liar)
    threading.Thread(target=liar.serve_forever, daemon=True).start()
    desk.visitors["status"] = 200
    desk.conf.write_text(
        f"hub_url=http://127.0.0.1:{liar.server_port}\n"
        f"gitea_url={desk.visitors['url']}\nsecret='{SECRET}'\n"
    )
    desk.commit("a.md", "text\n")
    # Act
    pushed = desk.push()
    liar.shutdown()
    liar.server_close()
    # Assert
    assert pushed.returncode != 0


# -- what the Hub has checked itself -----------------------------------------


@pytest.fixture
def unasked(no_hub):
    """A public project; the Hub does not answer, so only a push that needs no
    answer arrives."""
    no_hub.conf.write_text(
        no_hub.conf.read_text().replace("secret=x", f"secret='{SECRET}'")
    )
    no_hub.visitors["status"] = 200
    _git("-C", str(no_hub.bare), "config", "receive.advertisePushOptions", "true")
    return no_hub


def _checked(desk, secret=SECRET):
    commit = desk.git("rev-parse", "HEAD").stdout.strip()
    signature = sign_gitea_body(f"scitex-checked {commit}".encode(), secret)
    return f"scitex-checked={commit}:{signature}"


def test_a_commit_the_hub_has_checked_is_not_checked_again(unasked):
    # Arrange
    option = _checked(unasked)
    # Act
    pushed = unasked.push("-o", option, "main")
    # Assert
    assert (pushed.returncode, pushed.stderr) == (0, "")


def test_another_commit_beside_the_checked_one_is_checked(unasked):
    # Arrange
    unasked.commit("b.md", "text\n")
    # Act
    pushed = unasked.push("-o", _checked(unasked), "main")
    # Assert
    assert pushed.returncode != 0


@pytest.mark.parametrize("secret", ["another secret", ""])
def test_only_the_hub_can_say_that_a_commit_was_checked(unasked, secret):
    # Arrange
    option = _checked(unasked, secret)
    # Act
    pushed = unasked.push("-o", option, "main")
    # Assert
    assert pushed.returncode != 0


def test_without_a_secret_no_commit_counts_as_checked(unasked):
    # Arrange
    unasked.conf.write_text(f"gitea_url={unasked.visitors['url']}\n")
    # Act
    pushed = unasked.push("-o", _checked(unasked, ""), "main")
    # Assert
    assert pushed.returncode != 0


# -- Gitea's own hooks -------------------------------------------------------


def _own_hook(desk, name, text):
    hook = desk.bare / "hooks" / name
    hook.write_text(f"#!/bin/sh\n{text}\n")
    hook.chmod(0o755)


def test_giteas_own_refusal_stands(desk):
    # Arrange
    _own_hook(desk, "pre-receive", "echo 'protected branch' >&2; exit 1")
    desk.commit("a.md", "text\n")
    # Act
    pushed = desk.push()
    # Assert
    assert (pushed.returncode != 0, "protected branch" in pushed.stderr) == (True, True)


def test_giteas_own_hooks_get_what_git_gives_them(desk):
    # Arrange
    for name in ("pre-receive", "post-receive"):
        _own_hook(desk, name, f"cat > {name}.seen")
    desk.commit("a.md", "text\n")
    # Act
    desk.push()
    # Assert
    assert [
        (desk.bare / f"{name}.seen").read_text().split()[2]
        for name in ("pre-receive", "post-receive")
    ] == ["refs/heads/main"] * 2


# -- the Hub's end alone -----------------------------------------------------


def _ask(body, signature):
    return Client().post(
        URL,
        body,
        content_type="application/octet-stream",
        headers={"X-Gitea-Signature": signature},
    )


def test_an_unsigned_question_is_refused(project):
    # Arrange
    # Act
    answer = Client().post(URL, b"x", content_type="application/octet-stream")
    # Assert
    assert answer.status_code == 403


def test_a_question_with_a_wrong_signature_is_refused(project):
    # Arrange
    # Act
    answer = _ask(b"x", "0" * 64)
    # Assert
    assert answer.status_code == 403


def test_the_answer_is_signed_together_with_the_question(project):
    # Arrange
    body = b"scitex-push-check 1\npc-owner\nlab\nprivate\n\n"
    signature = sign_gitea_body(body, SECRET)
    # Act
    answer = _ask(body, signature)
    # Assert
    assert answer[ANSWER_HEADER] == sign_gitea_body(
        signature.encode() + b"\nok\n", SECRET
    )


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Real-IP", "CF-Connecting-IP"])
def test_a_call_through_the_public_front_door_is_not_answered(project, header):
    # Arrange
    body = b"scitex-push-check 1\npc-owner\nlab\nprivate\n\n"
    signature = sign_gitea_body(body, SECRET)
    # Act
    answer = Client().post(
        URL,
        body,
        content_type="application/octet-stream",
        headers={"X-Gitea-Signature": signature, header: "192.0.2.7"},
    )
    # Assert
    assert answer.status_code == 404
