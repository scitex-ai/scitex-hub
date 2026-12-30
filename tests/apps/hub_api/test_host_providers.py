"""The Hub's providers for the SDK host capabilities a leaf API calls.

``scitex_sdk.host.download_link`` (signed links: one file, or one zip) and
``scitex_sdk.host.require_storage_write`` (the upload path's check), through
the Hub's real settings, users, project rows and project directory; the
signed URLs are fetched through the full URLconf.
"""

from __future__ import annotations

import io
import tempfile
import zipfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import Client, RequestFactory, TestCase, override_settings
from scitex_sdk.host import (
    AccessError,
    ProjectAccess,
    download_link,
    require_storage_write,
)

from apps.infra.project_app.models import Project, ProjectMembership

PASSWORD = "TestPass123!"  # pragma: allowlist secret
BUNDLE = ".scitex/live_paper/bundle"


def _raised(call):
    try:
        call()
    except Exception as exc:  # noqa: BLE001 - the tests inspect it
        return exc
    return None


class HostProvidersTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="hp-owner", password=PASSWORD)
        cls.reader = User.objects.create_user(username="hp-reader", password=PASSWORD)
        cls.stranger = User.objects.create_user(username="hp-out", password=PASSWORD)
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
        self.root = Path(tmp.name) / "data" / "users" / "hp-owner" / "proj" / "lab"
        bundle = self.root / BUNDLE
        bundle.mkdir(parents=True)
        (bundle / "manuscript.pdf").write_bytes(b"%PDF-1.7\n%%EOF\n")
        (bundle / "claims.json").write_text('{"claims": []}')

    def _request(self, user):
        request = RequestFactory().get("/")
        request.user = user
        return request

    def _access(self, user=None):
        return ProjectAccess("hp-owner/lab", "lab", self.root, can_write=True)

    def _link(self, user, paths, **kwargs):
        return download_link(self._request(user), self._access(), paths, **kwargs)

    def test_a_file_link_serves_the_pdf_as_an_attachment(self):
        # Arrange
        link = self._link(self.reader, f"{BUNDLE}/manuscript.pdf")
        # Act
        response = Client().get(link.url)
        # Assert
        assert (
            response.status_code,
            response["Content-Type"],
            "attachment" in response["Content-Disposition"],
            b"".join(response.streaming_content)[:5],
        ) == (200, "application/pdf", True, b"%PDF-")

    def test_an_archive_link_serves_one_named_zip_of_the_files(self):
        # Arrange
        paths = [f"{BUNDLE}/manuscript.pdf", f"{BUNDLE}/claims.json"]
        link = self._link(self.reader, paths, filename="lab-live-paper.zip")
        # Act
        response = Client().get(link.url)
        body = b"".join(response.streaming_content)
        names = zipfile.ZipFile(io.BytesIO(body)).namelist()
        # Assert
        assert (
            response["Content-Type"],
            'filename="lab-live-paper.zip"' in response["Content-Disposition"],
            names,
        ) == ("application/zip", True, paths)

    def test_a_stranger_gets_no_link(self):
        # Arrange
        path = f"{BUNDLE}/manuscript.pdf"
        # Act
        error = _raised(lambda: self._link(self.stranger, path))
        # Assert
        assert isinstance(error, AccessError) and error.status == 404

    def test_an_archive_link_stops_working_when_access_is_revoked(self):
        # Arrange
        paths = [f"{BUNDLE}/claims.json"]
        link = self._link(self.reader, paths, filename="x.zip")
        ProjectMembership.objects.filter(user=self.reader).delete()
        # Act
        response = Client().get(link.url)
        # Assert
        assert response.status_code == 404

    def test_a_tampered_archive_token_is_not_found(self):
        # Arrange
        link = self._link(self.reader, [f"{BUNDLE}/claims.json"], filename="x.zip")
        # Act
        response = Client().get(link.url[:-3] + "abc")
        # Assert
        assert response.status_code == 404

    def test_the_storage_gate_admits_a_small_write(self):
        # Arrange
        request = self._request(self.owner)
        # Act
        outcome = _raised(
            lambda: require_storage_write(request, self._access(), incoming_sizes=[10])
        )
        # Assert
        assert outcome is None
