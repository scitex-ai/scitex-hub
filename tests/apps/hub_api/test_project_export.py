"""/api/v1/hub/projects/{id}/export: a program with a key takes a project's files out.

Every call goes over HTTP through the Hub's full middleware and URLconf, with
real users, a real project and membership rows, real API keys and a real
project directory under a temporary ``BASE_DIR``: no handler is called
directly. The signed zip is read back with :mod:`zipfile`.
"""

from __future__ import annotations

import io
import tempfile
import time
import zipfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core import signing
from django.test import Client, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.hub_api import _export
from apps.infra.project_app.models import Project, ProjectMembership
from apps.workspace.console_app.models import UserQuota

API = "/api/v1/hub/projects"
PROJECT = "ex-owner~lab"
PASSWORD = "TestPass123!"  # pragma: allowlist secret


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


class _PastSigner(signing.TimestampSigner):
    """A real signer whose clock reads two hours ago: it mints expired tokens."""

    def timestamp(self):
        return signing.b62_encode(int(time.time()) - 2 * 3600)


class HubProjectExportTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="ex-owner", password=PASSWORD)
        cls.reader = User.objects.create_user(username="ex-reader", password=PASSWORD)
        cls.stranger = User.objects.create_user(username="ex-out", password=PASSWORD)
        cls.project = Project.objects.create(
            slug="lab", owner=cls.owner, name="lab", visibility="private"
        )
        ProjectMembership.objects.create(
            project=cls.project, user=cls.reader, permission_level="read"
        )

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        overrides = override_settings(BASE_DIR=Path(tmp.name))
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.root = Path(tmp.name) / "data" / "users" / "ex-owner" / "proj" / "lab"
        (self.root / "data").mkdir(parents=True)
        (self.root / "data" / "raw.csv").write_text("a,b\n1,2\n")
        (self.root / "README.md").write_text("# lab\n")
        (self.root / ".env").write_text("SECRET=1\n")
        (self.root / ".git").mkdir()
        (self.root / ".git" / "config").write_text("[core]\n")
        outside = Path(tmp.name) / "outside.txt"
        outside.write_text("not in the project\n")
        (self.root / "escape.txt").symlink_to(outside)
        self.client = Client()

    def _token(self, user, scopes=("hub:projects:read",)):
        _row, raw = APIKey.create_key(user, "export", scopes=list(scopes))
        return raw

    def _export(self, user=None, raw=None, project=PROJECT):
        raw = raw or self._token(user or self.owner)
        return self.client.post(
            f"{API}/{project}/export",
            "{}",
            content_type="application/json",
            **_auth(raw),
        )

    def _names(self, response):
        body = b"".join(response.streaming_content)
        return sorted(zipfile.ZipFile(io.BytesIO(body)).namelist())

    def _expired_url(self):
        signer = _PastSigner(salt=_export._EXPORT_SALT)
        token = signer.sign_object({"p": self.project.pk, "u": self.owner.pk})
        return f"/signed/exports/{token}"

    # -- export ----------------------------------------------------------------

    def test_export_answers_a_signed_zip_url(self):
        # Arrange
        expected = (200, PROJECT, "zip", True, None)
        # Act
        response = self._export()
        data = response.json()["data"]
        # Assert
        assert (
            response.status_code,
            data["project_id"],
            data["format"],
            data["download_url"].startswith(f"{settings.SITE_URL}/signed/exports/"),
            data["size_bytes"],
        ) == expected

    def test_downloaded_zip_holds_listed_files_only(self):
        # Arrange
        url = self._export().json()["data"]["download_url"]
        # Act
        response = Client().get(url)
        # Assert
        assert (response.status_code, self._names(response)) == (
            200,
            ["README.md", "data/raw.csv"],
        )

    def test_downloaded_zip_carries_file_bytes(self):
        # Arrange
        url = self._export().json()["data"]["download_url"]
        # Act
        body = b"".join(Client().get(url).streaming_content)
        # Assert
        assert zipfile.ZipFile(io.BytesIO(body)).read("data/raw.csv") == b"a,b\n1,2\n"

    def test_a_read_member_can_export(self):
        # Arrange
        url = self._export(self.reader).json()["data"]["download_url"]
        # Act
        response = Client().get(url)
        # Assert
        assert self._names(response) == ["README.md", "data/raw.csv"]

    def test_a_stranger_gets_not_found(self):
        # Arrange
        raw = self._token(self.stranger)
        # Act
        response = self._export(raw=raw)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.unknown_project",
        )

    def test_a_token_without_projects_read_is_forbidden(self):
        # Arrange
        raw = self._token(self.owner, ["hub:files:read"])
        # Act
        response = self._export(raw=raw)
        # Assert
        assert response.status_code == 403

    def test_an_export_over_the_quota_is_too_large(self):
        # Arrange
        UserQuota.objects.create(user=self.owner, storage_total_gb=0)
        # Act
        response = self._export()
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            413,
            "hub.export_too_large",
        )

    # -- signed route ----------------------------------------------------------

    def test_a_tampered_export_token_is_refused(self):
        # Arrange
        url = self._export().json()["data"]["download_url"]
        # Act
        response = Client().get(url[:-2] + ("AA" if not url.endswith("AA") else "BB"))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.not_found",
        )

    def test_an_expired_export_token_is_refused(self):
        # Arrange
        url = self._expired_url()
        # Act
        response = Client().get(url)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.not_found",
        )

    def test_a_removed_member_loses_the_download(self):
        # Arrange
        url = self._export(self.reader).json()["data"]["download_url"]
        ProjectMembership.objects.filter(user=self.reader).delete()
        # Act
        response = Client().get(url)
        # Assert
        assert response.status_code == 404

    # -- session Download ZIP --------------------------------------------------

    def test_session_download_zip_works_for_a_member(self):
        # Arrange
        self.client.force_login(self.reader)
        # Act
        response = self.client.get("/ex-owner/lab/archive.zip")
        # Assert
        assert (response.status_code, self._names(response)) == (
            200,
            ["README.md", "data/raw.csv"],
        )

    def test_session_download_zip_refuses_a_stranger(self):
        # Arrange
        self.client.force_login(self.stranger)
        # Act
        response = self.client.get("/ex-owner/lab/archive.zip")
        # Assert
        assert response.status_code == 404


class CloneUrlsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="cu-owner", password=PASSWORD)
        Project.objects.create(slug="lab", owner=cls.owner, name="lab")

    def _clone_urls(self):
        _row, raw = APIKey.create_key(self.owner, "c", scopes=["hub:projects:read"])
        response = Client().get(f"{API}/cu-owner~lab", **_auth(raw))
        return response.json()["data"]["clone_urls"]

    @override_settings(
        SCITEX_HUB_GITEA_URL="http://127.0.0.1:3000",
        SCITEX_HUB_GIT_DOMAIN="gitea",
        SCITEX_HUB_GITEA_SSH_PORT="2222",
    )
    def test_clone_urls_are_null_for_internal_hosts(self):
        # Arrange
        expected = {"https": None, "ssh": None}
        # Act
        urls = self._clone_urls()
        # Assert
        assert urls == expected

    @override_settings(
        SCITEX_HUB_GITEA_URL="https://git.scitex.ai",
        SCITEX_HUB_GIT_DOMAIN="git.scitex.ai",
        SCITEX_HUB_GITEA_SSH_PORT="2222",
    )
    def test_clone_urls_keep_public_hosts(self):
        # Arrange
        expected = {
            "https": "https://git.scitex.ai/cu-owner/lab.git",
            "ssh": "ssh://git@git.scitex.ai:2222/cu-owner/lab.git",
        }
        # Act
        urls = self._clone_urls()
        # Assert
        assert urls == expected
