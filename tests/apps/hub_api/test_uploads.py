"""/api/v1/hub/uploads: reserve a signed PUT URL, send the bytes, find the file.

Real users, project, API keys and project directory; every step is an HTTP
request through the Hub's middleware and URLconf.
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core import signing
from django.test import Client, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.hub_api import _transfer
from apps.infra.project_app.models import Project

API = "/api/v1/hub/uploads"
PROJECT = "up-owner/lab"
PASSWORD = "TestPass123!"  # pragma: allowlist secret


class _PastSigner(signing.TimestampSigner):
    """A real signer whose clock reads two hours ago: it mints expired tokens."""

    def timestamp(self):
        return signing.b62_encode(int(time.time()) - 2 * 3600)


class HubUploadsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="up-owner", password=PASSWORD)
        Project.objects.create(
            slug="lab", owner=cls.owner, name="lab", visibility="private"
        )

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        overrides = override_settings(BASE_DIR=Path(tmp.name))
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.root = Path(tmp.name) / "data" / "users" / "up-owner" / "proj" / "lab"
        self.root.mkdir(parents=True)
        _row, raw = APIKey.create_key(self.owner, "up", scopes=["hub:*:write"])
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {raw}"}
        self.client = Client()

    def _reserve(self, path="data/big.bin", size=5, key="u-1"):
        response = self.client.post(
            API,
            json.dumps({"project": PROJECT, "path": path, "size_bytes": size}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
            **self.auth,
        )
        return response

    def _put(self, url, body):
        return Client().put(url, body, content_type="application/octet-stream")

    def test_create_reserves_a_pending_upload_with_a_signed_url(self):
        # Arrange
        size = 5
        # Act
        response = self._reserve(size=size)
        data = response.json()["data"]
        # Assert
        assert (
            response.status_code,
            data["state"],
            data["path"],
            data["upload_url"] == f"{settings.SITE_URL}/signed/uploads/{data['id']}",
            response["Location"].startswith(f"{API}/"),
        ) == (201, "pending", "data/big.bin", True, True)

    def test_the_full_flow_puts_bytes_and_files_get_finds_them(self):
        # Arrange
        upload = self._reserve().json()["data"]
        # Act
        put = self._put(upload["upload_url"], b"hello")
        state = self.client.get(
            f"{API}/{upload['id']}", {"project": PROJECT}, **self.auth
        ).json()["data"]["state"]
        found = self.client.get(
            "/api/v1/hub/files/data~big.bin", {"project": PROJECT}, **self.auth
        ).json()["data"]
        # Assert
        assert (
            put.status_code,
            state,
            found["size_bytes"],
            (self.root / "data" / "big.bin").read_bytes(),
        ) == (201, "completed", 5, b"hello")

    def test_a_put_with_a_key_into_a_public_project_writes_nothing(self):
        # Arrange
        key = ("gh" + "p_" + "aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbCdE").encode()
        Project.objects.filter(slug="lab").update(visibility="public")
        upload = self._reserve(path="data/a.env", size=len(key)).json()["data"]
        # Act
        response = self._put(upload["upload_url"], key)
        # Assert
        assert (
            response.status_code,
            response.json()["code"],
            list(self.root.iterdir()),
        ) == (422, "hub.keys_in_change", [])

    def test_an_oversize_put_is_refused_and_writes_nothing(self):
        # Arrange
        upload = self._reserve(size=3).json()["data"]
        # Act
        response = self._put(upload["upload_url"], b"too long")
        # Assert
        assert (
            response.status_code,
            response.json()["code"],
            (self.root / "data" / "big.bin").exists(),
        ) == (413, "hub.upload_too_large", False)

    def test_a_tampered_upload_token_is_refused(self):
        # Arrange
        upload = self._reserve().json()["data"]
        tampered = upload["upload_url"][:-1] + (
            "A" if not upload["upload_url"].endswith("A") else "B"
        )
        # Act
        response = self._put(tampered, b"hello")
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.not_found",
        )

    def test_an_expired_upload_is_not_found_and_refuses_bytes(self):
        # Arrange
        upload = self._reserve().json()["data"]
        payload = signing.TimestampSigner(salt=_transfer._UPLOAD_SALT).unsign_object(
            upload["id"]
        )
        expired = _PastSigner(salt=_transfer._UPLOAD_SALT).sign_object(payload)
        # Act
        put = self._put(f"/signed/uploads/{expired}", b"hello")
        got = self.client.get(f"{API}/{expired}", {"project": PROJECT}, **self.auth)
        # Assert
        assert (put.status_code, got.status_code, got.json()["code"]) == (
            404,
            404,
            "api.not_found",
        )

    def test_a_size_above_the_cap_is_refused_up_front(self):
        # Arrange
        size = _transfer.MAX_UPLOAD_BYTES + 1
        # Act
        response = self._reserve(size=size)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "hub.invalid_size",
        )

    def test_a_size_above_the_account_quota_is_refused_by_the_storage_gate(self):
        # Arrange
        size = 200 * 1024 * 1024  # above the default 100 MB per-file quota
        # Act
        response = self._reserve(size=size)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            403,
            "host.quota_exceeded",
        )
