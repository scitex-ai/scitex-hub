"""Renaming a project moves its URL, Gitea repository and directory together.

Real pieces only: the Hub's URLconf through Django's test client, real API
keys, a real project directory (a Git clone with an ``origin``) under a
temporary ``BASE_DIR``, and a local HTTP server standing in for Gitea's REST
API (it records each call and can be told to fail).
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project, ProjectMembership, ProjectSlugHistory

API = "/api/v1/hub/projects"
PASSWORD = "TestPass123!"  # pragma: allowlist secret


class FakeGitea:
    """Gitea's ``PATCH /api/v1/repos/{owner}/{repo}``; ``fail`` answers 500."""

    def __init__(self):
        self.calls = []
        self.fail = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_PATCH(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                fake.calls.append((self.path, body))
                if fake.fail:
                    return self._answer(500, {"message": "gitea is down"})
                owner = self.path.split("/")[4]
                name = body["name"]
                return self._answer(
                    200,
                    {
                        "name": name,
                        "html_url": f"http://git.test/{owner}/{name}",
                        "clone_url": f"http://git.test/{owner}/{name}.git",
                        "ssh_url": f"ssh://git@git.test/{owner}/{name}.git",
                    },
                )

            def do_GET(self):
                return self._answer(404, {"message": "not found"})

            do_POST = do_GET

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


class ProjectRenameTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="rn-owner", password=PASSWORD)
        cls.writer = User.objects.create_user(username="rn-writer", password=PASSWORD)
        cls.project = Project.objects.create(
            slug="seri-survey-demo",
            name="seri-survey-demo",
            owner=cls.owner,
            visibility="private",
        )
        ProjectMembership.objects.create(
            project=cls.project, user=cls.writer, permission_level="write"
        )

    def setUp(self):
        self.gitea = FakeGitea()
        self.addCleanup(self.gitea.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        overrides = override_settings(
            BASE_DIR=Path(tmp.name), GITEA_URL=self.gitea.url, GITEA_TOKEN="t"
        )
        overrides.enable()
        self.addCleanup(overrides.disable)
        Project.objects.filter(pk=self.project.pk).update(
            gitea_enabled=True, gitea_repo_id=7, gitea_repo_name="seri-survey-demo"
        )
        self.project.refresh_from_db()
        self.base = Path(tmp.name) / "data" / "users" / "rn-owner" / "proj"
        self.old_dir = self.base / "seri-survey-demo"
        self.new_dir = self.base / "seri-demo"
        self.old_dir.mkdir(parents=True)
        (self.old_dir / "README.md").write_text("# survey\n")
        _git(self.old_dir, "init", "-q")
        _git(
            self.old_dir,
            "remote",
            "add",
            "origin",
            "http://git.test/rn-owner/seri-survey-demo.git",
        )
        self.client = Client()

    def _key(self, user):
        _row, raw = APIKey.create_key(user, "rn", scopes=["hub:projects:write"])
        return raw

    def _rename(self, name="seri-demo", confirm="rn-owner/seri-survey-demo", user=None):
        return self.client.post(
            f"{API}/rn-owner~seri-survey-demo/rename",
            json.dumps({"name": name, "confirm": confirm}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="k-1",
            HTTP_AUTHORIZATION=f"Bearer {self._key(user or self.owner)}",
        )

    # -- the rename ------------------------------------------------------------

    def test_rename_moves_the_url_the_gitea_repository_and_the_directory(self):
        # Act
        response = self._rename()
        # Assert
        self.project.refresh_from_db()
        assert (
            response.status_code,
            response.json()["data"]["handle"],
            (self.project.slug, self.project.name, self.project.gitea_repo_name),
            self.gitea.calls,
            self.old_dir.exists(),
            (self.new_dir / "README.md").read_text(),
            _git(self.new_dir, "remote", "get-url", "origin"),
            list(ProjectSlugHistory.objects.values_list("old_slug", "project_id")),
        ) == (
            200,
            "rn-owner/seri-demo",
            ("seri-demo", "seri-demo", "seri-demo"),
            [("/api/v1/repos/rn-owner/seri-survey-demo", {"name": "seri-demo"})],
            False,
            "# survey\n",
            "http://git.test/rn-owner/seri-demo.git",
            [("seri-survey-demo", self.project.pk)],
        )

    def test_the_old_url_redirects_to_the_new_one_for_a_viewer(self):
        # Arrange
        self._rename()
        viewer = Client()
        viewer.force_login(self.owner)
        stranger = Client()
        # Act
        moved = viewer.get("/rn-owner/seri-survey-demo/blob/README.md?x=1")
        hidden = stranger.get("/rn-owner/seri-survey-demo/")
        # Assert
        assert (moved.status_code, moved["Location"], hidden.status_code) == (
            302,
            "/rn-owner/seri-demo/blob/README.md?x=1",
            404,
        )

    # -- failures are undone ---------------------------------------------------

    def test_a_gitea_failure_moves_the_directory_back_and_changes_nothing(self):
        # Arrange
        self.gitea.fail = True
        # Act
        response = self._rename()
        # Assert
        self.project.refresh_from_db()
        assert (
            response.status_code,
            response.json()["code"],
            self.project.slug,
            (self.old_dir / "README.md").exists(),
            self.new_dir.exists(),
            ProjectSlugHistory.objects.count(),
        ) == (502, "hub.rename_failed", "seri-survey-demo", True, False, 0)

    def test_a_database_failure_renames_gitea_back_and_moves_the_directory_back(self):
        # Arrange: another project already holds the Gitea name, so the row
        # cannot be saved after the directory and Gitea steps succeeded.
        Project.objects.create(
            slug="other",
            name="other",
            owner=self.owner,
            gitea_enabled=True,
            gitea_repo_name="seri-demo",
        )
        # Act
        response = self._rename()
        # Assert
        self.project.refresh_from_db()
        assert (
            response.status_code,
            [body["name"] for _path, body in self.gitea.calls],
            self.project.slug,
            (self.old_dir / "README.md").exists(),
            self.new_dir.exists(),
            ProjectSlugHistory.objects.count(),
        ) == (
            502,
            ["seri-demo", "seri-survey-demo"],
            "seri-survey-demo",
            True,
            False,
            0,
        )

    # -- refusals ----------------------------------------------------------------

    def test_a_name_already_taken_is_refused_before_anything_moves(self):
        # Arrange
        Project.objects.create(slug="seri-demo", name="seri-demo", owner=self.owner)
        # Act
        response = self._rename()
        # Assert
        assert (
            response.status_code,
            response.json()["code"],
            self.gitea.calls,
            self.old_dir.exists(),
        ) == (409, "hub.project_exists", [], True)

    def test_without_naming_the_project_the_rename_is_refused(self):
        # Act
        response = self._rename(confirm="seri-demo")
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "hub.confirmation_mismatch",
        )

    def test_an_invalid_name_is_refused(self):
        # Act
        response = self._rename(name="../escape")
        # Assert
        assert (response.status_code, response.json()["code"], self.gitea.calls) == (
            400,
            "hub.invalid_name",
            [],
        )

    def test_a_collaborator_who_is_not_the_owner_gets_403(self):
        # Act
        response = self._rename(user=self.writer)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            403,
            "hub.owner_only",
        )

    # -- the settings page -------------------------------------------------------

    def test_the_settings_page_renames_only_when_confirmed(self):
        # Arrange
        page = Client()
        page.force_login(self.owner)
        url = "/rn-owner/seri-survey-demo/settings/"
        form = {"action": "update_general", "name": "seri-demo", "description": ""}
        # Act
        unconfirmed = page.post(url, form)
        slug_after_unconfirmed = Project.objects.get(pk=self.project.pk).slug
        confirmed = page.post(url, {**form, "rename_confirmed": "1"})
        # Assert
        assert (
            unconfirmed.status_code,
            slug_after_unconfirmed,
            confirmed.status_code,
            confirmed["Location"],
            Project.objects.get(pk=self.project.pk).slug,
        ) == (
            302,
            "seri-survey-demo",
            302,
            "/rn-owner/seri-demo/settings/",
            "seri-demo",
        )


def test_a_reserved_route_404_is_not_looked_up_as_an_old_project_url():
    """/api/v1/<a>/<b> looks like /<owner>/<slug> but is a route: no DB query.

    Without the database (no django_db mark) any query raises, so this proves the
    old-slug lookup stops at the reserved first segment.
    """
    from django.test import RequestFactory

    from apps.infra.project_app.middleware_slug_redirect import renamed_location

    for path in ("/api/v1/no-such-package/things", "/static/a/b.css", "/admin/x/y/"):
        assert renamed_location(RequestFactory().get(path)) is None
