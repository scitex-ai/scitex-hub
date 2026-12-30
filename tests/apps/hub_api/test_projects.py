"""/api/v1/hub/projects over real HTTP: full CRUD, validate, roles and legacy."""

from __future__ import annotations

import json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project, ProjectMembership

API = "/api/v1/hub/projects"
PASSWORD = "TestPass123!"  # pragma: allowlist secret


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


class HubProjectsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="prj-owner", password=PASSWORD)
        cls.member = User.objects.create_user(username="prj-member", password=PASSWORD)
        cls.stranger = User.objects.create_user(
            username="prj-stranger", password=PASSWORD
        )
        cls.project = Project.objects.create(
            name="eeg",
            slug="eeg",
            owner=cls.owner,
            visibility="private",
            description="d",
        )
        ProjectMembership.objects.create(
            project=cls.project, user=cls.member, permission_level="read"
        )

    def setUp(self):
        self.client = Client()
        _r, self.writer = APIKey.create_key(
            self.owner, "w", scopes=["hub:projects:write"]
        )
        _r, self.member_key = APIKey.create_key(
            self.member, "m", scopes=["hub:projects:write"]
        )
        _r, self.stranger_key = APIKey.create_key(self.stranger, "s", scopes=["*"])

    def _send(self, method, url, data, raw, key="k-1"):
        return getattr(self.client, method)(
            url,
            json.dumps(data),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
            **_auth(raw),
        )

    def test_a_token_creates_a_project_it_can_then_read(self):
        # Arrange
        body = {"name": "agent-run", "description": "from a script"}
        # Act
        created = self._send("post", API, body, self.writer)
        data = created.json()["data"]
        fetched = self.client.get(f"{API}/{data['id']}", **_auth(self.writer)).json()[
            "data"
        ]
        # Assert
        assert (
            created.status_code,
            created["Location"],
            data["handle"],
            data["visibility"],
            data["role"],
            data["uid"].startswith("prj_"),
            fetched["uid"],
        ) == (
            201,
            f"{API}/prj-owner~agent-run",
            "prj-owner/agent-run",
            "private",
            "owner",
            True,
            data["uid"],
        )

    def test_a_token_creates_an_app_project_with_its_category(self):
        # Arrange
        body = {"name": "tool_app", "is_app": True, "app_category": "writing"}
        # Act
        created = self._send("post", API, body, self.writer)
        project = Project.objects.get(owner=self.owner, slug="tool_app")
        # Assert
        assert (
            created.status_code,
            created.json()["data"]["is_app"],
            project.is_app,
            project.app_category,
        ) == (201, True, True, "writing")

    def test_an_app_category_without_is_app_is_refused(self):
        # Arrange
        body = {"name": "not-an-app", "app_category": "writing"}
        # Act
        response = self._send("post", API, body, self.writer)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "hub.app_category_needs_app",
        )

    def test_app_categories_match_the_app_store_choices(self):
        # Arrange
        from apps.infra.hub_api._projects import APP_CATEGORIES
        from apps.workspace.apps_app.models import CATEGORY_CHOICES

        # Act
        store = tuple(value for value, _label in CATEGORY_CHOICES)
        # Assert
        assert APP_CATEGORIES == store

    def test_a_duplicate_name_is_a_conflict_not_a_renamed_copy(self):
        # Arrange
        body = {"name": "eeg"}
        # Act
        response = self._send("post", API, body, self.writer)
        # Assert
        assert (
            response.status_code,
            response.json()["code"],
            Project.objects.filter(owner=self.owner).count(),
        ) == (409, "hub.project_exists", 1)

    def test_validate_reports_availability_without_writing(self):
        # Arrange
        url = f"{API}/validate"
        # Act
        taken = self.client.post(
            url,
            json.dumps({"name": "eeg"}),
            content_type="application/json",
            **_auth(self.writer),
        ).json()["data"]
        free = self.client.post(
            url,
            json.dumps({"name": "fresh"}),
            content_type="application/json",
            **_auth(self.writer),
        ).json()["data"]
        # Assert
        assert (
            (taken["available"], taken["reason"]),
            (free["available"], free["slug"]),
        ) == (
            (False, "exists"),
            (True, "fresh"),
        )

    def test_the_list_holds_owned_and_shared_projects_only(self):
        # Arrange
        Project.objects.create(name="other", slug="other", owner=self.stranger)
        # Act
        body = self.client.get(API, **_auth(self.member_key)).json()
        # Assert
        assert ([p["handle"] for p in body["data"]], body["data"][0]["role"]) == (
            ["prj-owner/eeg"],
            "read",
        )

    def test_a_private_project_is_not_found_for_a_stranger(self):
        # Arrange
        url = f"{API}/prj-owner~eeg"
        # Act
        response = self.client.get(url, **_auth(self.stranger_key))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.unknown_project",
        )

    def test_the_uid_resolves_like_the_handle(self):
        # Arrange
        uid = f"prj_{self.project.uid.hex}"
        # Act
        body = self.client.get(f"{API}/{uid}", **_auth(self.writer)).json()["data"]
        # Assert
        assert body["handle"] == "prj-owner/eeg"

    def test_the_owner_updates_description_and_visibility(self):
        # Arrange
        body = {"description": "new", "visibility": "public"}
        _r, full = APIKey.create_key(self.owner, "full", scopes=["*"])
        # Act: who can see it is changed only with full rights (_full_rights).
        data = self._send("patch", f"{API}/prj-owner~eeg", body, full).json()["data"]
        # Assert
        assert (data["description"], data["visibility"]) == ("new", "public")

    def test_a_read_member_cannot_edit(self):
        # Arrange
        body = {"description": "hijack"}
        # Act
        response = self._send("patch", f"{API}/prj-owner~eeg", body, self.member_key)
        # Assert
        assert (
            response.status_code,
            Project.objects.get(pk=self.project.pk).description,
        ) == (
            403,
            "d",
        )

    def test_delete_needs_the_handle_typed_out(self):
        # Arrange
        body = {"confirm": "eeg"}
        # Act
        response = self._send("delete", f"{API}/prj-owner~eeg", body, self.writer)
        # Assert
        assert (
            response.json()["code"],
            Project.objects.filter(pk=self.project.pk).exists(),
        ) == (
            "hub.confirmation_mismatch",
            True,
        )

    def test_the_owner_deletes_with_confirmation(self):
        # Arrange
        doomed = Project.objects.create(name="tmp", slug="tmp", owner=self.owner)
        # Act
        response = self._send(
            "delete", f"{API}/prj-owner~tmp", {"confirm": "prj-owner/tmp"}, self.writer
        )
        # Assert
        assert (
            response.status_code,
            Project.objects.filter(pk=doomed.pk).exists(),
        ) == (
            204,
            False,
        )

    def test_a_member_cannot_delete(self):
        # Arrange
        body = {"confirm": "prj-owner/eeg"}
        # Act
        response = self._send("delete", f"{API}/prj-owner~eeg", body, self.member_key)
        # Assert
        assert response.json()["code"] == "hub.owner_only"

    def test_a_read_scoped_token_cannot_create(self):
        # Arrange
        _r, reader = APIKey.create_key(self.owner, "r", scopes=["*:read"])
        # Act
        response = self._send("post", API, {"name": "nope"}, reader)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            403,
            "api.insufficient_scope",
        )


class LegacyProjectRoutesTest(TestCase):
    """The legacy CLI routes keep working, link to v1, and now honour key scopes."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="prj-legacy", password=PASSWORD)

    def _create(self, raw):
        return Client().post(
            "/api/project/create/",
            json.dumps({"name": "legacy-run"}),
            content_type="application/json",
            **_auth(raw),
        )

    def test_a_publish_only_key_can_no_longer_create_projects(self):
        # Arrange
        _r, raw = APIKey.create_key(self.user, "cli", scopes=["publish"])
        # Act
        response = self._create(raw)
        # Assert
        assert (
            response.status_code,
            Project.objects.filter(owner=self.user).exists(),
        ) == (
            403,
            False,
        )

    def test_a_project_write_key_still_creates_and_gets_a_v1_link(self):
        # Arrange
        _r, raw = APIKey.create_key(self.user, "cli", scopes=["project:write"])
        # Act
        response = self._create(raw)
        # Assert
        assert (
            response.status_code,
            "/api/v1/hub/projects" in response.get("Link", ""),
        ) == (
            201,
            True,
        )
