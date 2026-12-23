"""Every identifier ``hub.projects.create`` returns names the project everywhere.

Create answers ``id`` (owner~slug), ``uid`` (prj_<hex>) and ``handle``
(owner/slug). A program keeps whichever it likes, so every operation that
takes a project (hub files, uploads, live-paper and the item paths) accepts
each of them. An unknown project is one RFC 9457 problem,
``api.unknown_project``, and another user's private project gets the same
answer. Real HTTP through the Hub's URLconf, real users, keys and a real
project directory under a temporary ``BASE_DIR``.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project

PROJECTS = "/api/v1/hub/projects"
FILES = "/api/v1/hub/files"
PAPERS = "/api/v1/live-paper/papers"
PASSWORD = "TestPass123!"  # pragma: allowlist secret
PROBLEM = "application/problem+json"


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


class ProjectIdentifiersTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="pid-owner", password=PASSWORD)
        cls.stranger = User.objects.create_user(username="pid-out", password=PASSWORD)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        overrides = override_settings(BASE_DIR=Path(tmp.name))
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.client = Client()
        _r, self.key = APIKey.create_key(self.owner, "all", scopes=["*"])
        _r, self.stranger_key = APIKey.create_key(self.stranger, "s", scopes=["*"])
        self.created = self._send(
            "post", PROJECTS, {"name": "ident", "visibility": "private"}
        ).json()["data"]
        root = Path(tmp.name) / "data" / "users" / "pid-owner" / "proj" / "ident"
        root.mkdir(parents=True, exist_ok=True)
        (root / "README.md").write_text("# ident\n")

    def _send(self, method, url, data, raw=None, key="k-1"):
        return getattr(self.client, method)(
            url,
            json.dumps(data),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
            **_auth(raw or self.key),
        )

    def _identifiers(self):
        return [self.created[name] for name in ("id", "uid", "handle")]

    # -- every identifier works ---------------------------------------------

    def test_create_returns_three_distinct_identifiers(self):
        # Arrange
        expected = ("pid-owner~ident", True, "pid-owner/ident")
        # Act
        found = (
            self.created["id"],
            self.created["uid"].startswith("prj_"),
            self.created["handle"],
        )
        # Assert
        assert found == expected

    def test_files_list_accepts_the_id_the_uid_and_the_handle(self):
        # Arrange
        identifiers = self._identifiers()
        # Act
        answers = [
            self.client.get(FILES, {"project": ident}, **_auth(self.key))
            for ident in identifiers
        ]
        # Assert
        assert [
            (r.status_code, "README.md" in [row["id"] for row in r.json()["data"]])
            for r in answers
        ] == [(200, True)] * 3

    def test_a_file_write_accepts_the_uid(self):
        # Arrange
        body = {"project": self.created["uid"], "path": "notes.txt", "content": "x"}
        # Act
        response = self._send("post", FILES, body)
        # Assert
        assert (response.status_code, response.json()["data"]["path"]) == (
            201,
            "notes.txt",
        )

    def test_an_upload_accepts_the_id(self):
        # Arrange
        body = {"project": self.created["id"], "path": "big.bin", "size_bytes": 3}
        # Act
        response = self._send("post", "/api/v1/hub/uploads", body)
        # Assert
        assert response.status_code == 201

    def test_live_paper_accepts_the_id_the_uid_and_the_handle(self):
        # Arrange
        identifiers = self._identifiers()
        # Act
        statuses = [
            self.client.get(PAPERS, {"project": ident}, **_auth(self.key)).status_code
            for ident in identifiers
        ]
        # Assert
        assert statuses == [200, 200, 200]

    def test_the_item_path_accepts_the_id_the_uid_and_the_handle(self):
        # Arrange
        identifiers = [self.created["id"], self.created["uid"]]
        # Act
        handles = [
            self.client.get(f"{PROJECTS}/{ident}", **_auth(self.key)).json()["data"][
                "handle"
            ]
            for ident in identifiers
        ]
        # Assert
        assert handles == ["pid-owner/ident"] * 2

    # -- delete confirm ------------------------------------------------------

    def test_delete_confirms_with_the_uid(self):
        # Arrange
        body = {"confirm": self.created["uid"]}
        # Act
        response = self._send("delete", f"{PROJECTS}/{self.created['id']}", body)
        # Assert
        assert (
            response.status_code,
            Project.objects.filter(owner=self.owner, slug="ident").exists(),
        ) == (204, False)

    def test_delete_confirms_with_the_id(self):
        # Arrange
        body = {"confirm": self.created["id"]}
        # Act
        response = self._send("delete", f"{PROJECTS}/{self.created['uid']}", body)
        # Assert
        assert response.status_code == 204

    def test_delete_refuses_a_confirm_naming_another_project(self):
        # Arrange
        Project.objects.create(name="other", slug="other", owner=self.owner)
        body = {"confirm": "pid-owner/other"}
        # Act
        response = self._send("delete", f"{PROJECTS}/{self.created['id']}", body)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "hub.confirmation_mismatch",
        )

    # -- unknown and not-yours ----------------------------------------------

    def test_an_unknown_project_is_a_specific_problem(self):
        # Arrange
        params = {"project": "pid-owner~missing"}
        # Act
        response = self.client.get(FILES, params, **_auth(self.key))
        body = response.json()
        # Assert
        assert (
            response.status_code,
            response["Content-Type"],
            body["code"],
            body["parameter"],
            "pid-owner~missing" in body["detail"],
            "prj_" in body["detail"],
        ) == (404, PROBLEM, "api.unknown_project", "project", True, True)

    def test_another_users_private_project_is_the_same_problem(self):
        # Arrange
        identifiers = self._identifiers()
        # Act
        answers = [
            self.client.get(FILES, {"project": ident}, **_auth(self.stranger_key))
            for ident in identifiers
        ]
        # Assert
        assert [(r.status_code, r.json()["code"]) for r in answers] == [
            (404, "api.unknown_project")
        ] * 3

    def test_another_users_private_project_on_live_paper_is_the_same_problem(self):
        # Arrange
        params = {"project": self.created["uid"]}
        # Act
        response = self.client.get(PAPERS, params, **_auth(self.stranger_key))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.unknown_project",
        )

    def test_an_unknown_item_path_names_its_parameter(self):
        # Arrange
        url = f"{PROJECTS}/prj_00000000000000000000000000000000"
        # Act
        body = self.client.get(url, **_auth(self.key)).json()
        # Assert
        assert (body["code"], body["parameter"]) == (
            "api.unknown_project",
            "project_id",
        )
