"""/api/v1/hub/image-versions and a project's ``image_version``.

Operator policy (2026-12-22): a project's image version is fixed but
switchable, and the IDs are shown. Calls go over HTTP through the Hub's full
middleware and URLconf, with real users, API keys, image files and a project
folder under a temporary ``BASE_DIR``. No mocks.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import yaml
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project, ProjectMembership

OLD = "sac-scitex-2026-1025-090159"
NEW = "sac-scitex-2026-1222-064419"
VERSIONS = "/api/v1/hub/image-versions"
PROJECT = "/api/v1/hub/projects/iv-owner~lab"
RECORD = ".scitex/agent/tools.yaml"


class ImageVersionsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("iv-owner")
        cls.reader = User.objects.create_user("iv-reader")
        cls.project = Project.objects.create(
            slug="lab", owner=cls.owner, name="lab", visibility="private"
        )
        ProjectMembership.objects.create(
            project=cls.project, user=cls.reader, permission_level="read"
        )

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        images = self.base / "images"
        images.mkdir()
        for name in (OLD, NEW):
            (images / f"{name}.sif").write_bytes(b"SIF")
        (images / "notes").mkdir()
        (images / "current-sandbox").symlink_to(f"{NEW}.sif")
        overrides = override_settings(
            BASE_DIR=self.base,
            USER_DATA_ROOT=str(self.base / "data" / "users"),
            SINGULARITY_IMAGE_PATH=str(images / "current-sandbox"),
            SCITEX_HUB_IMAGE_VERSIONS_DIR="",
        )
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.root = self.base / "data" / "users" / "iv-owner" / "proj" / "lab"
        self.root.mkdir(parents=True, exist_ok=True)

    def _key(self, user):
        _key, raw = APIKey.create_key(user, name="t", scopes=["*"])
        return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}

    def _switch(self, version, user=None):
        return Client().generic(
            "PATCH",
            PROJECT,
            data=json.dumps({"image_version": version}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=f"iv-{version}",
            **self._key(user or self.owner),
        )

    def _rows(self):
        answer = Client().get(
            VERSIONS, {"project": "iv-owner/lab"}, **self._key(self.owner)
        )
        return answer.json()["data"]

    def _record(self, version, **other):
        target = self.root / RECORD
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump({"container": {"version": version}, **other}))

    def _recorded(self):
        return yaml.safe_load((self.root / RECORD).read_text())

    def test_the_kept_versions_are_listed_by_id(self):
        # Arrange
        expected = [NEW, OLD]
        # Act
        ids = [row["id"] for row in self._rows()]
        # Assert
        assert ids == expected

    def test_the_shared_version_is_marked_current(self):
        # Arrange
        expected = {NEW: True, OLD: False}
        # Act
        current = {row["id"]: row["current"] for row in self._rows()}
        # Assert
        assert current == expected

    def test_the_project_s_version_is_marked_selected(self):
        # Arrange
        self._record(OLD)
        # Act
        selected = [row["id"] for row in self._rows() if row["selected"]]
        # Assert
        assert selected == [OLD]

    def test_an_empty_record_selects_nothing(self):
        # Arrange
        self._record("")
        # Act
        selected = [row["id"] for row in self._rows() if row["selected"]]
        # Assert
        assert selected == []

    def test_the_owner_switches_the_version(self):
        # Arrange
        self._record(NEW)
        # Act
        self._switch(OLD)
        # Assert
        assert self._recorded()["container"]["version"] == OLD

    def test_a_switch_answers_the_version(self):
        # Arrange
        self._record(NEW)
        # Act
        answer = self._switch(OLD)
        # Assert
        assert answer.json()["data"]["image_version"] == OLD

    def test_a_switch_keeps_the_other_keys(self):
        # Arrange
        self._record(NEW, tools=["plt"])
        # Act
        self._switch(OLD)
        # Assert
        assert self._recorded()["tools"] == ["plt"]

    def _mode(self):
        return (self.root / RECORD).stat().st_mode & 0o777

    def test_a_switch_keeps_the_record_s_mode(self):
        # Arrange
        self._record(NEW)
        (self.root / RECORD).chmod(0o640)
        # Act
        self._switch(OLD)
        # Assert
        assert self._mode() == 0o640

    def test_a_new_record_is_for_the_owner_and_the_group_only(self):
        # Arrange
        assert_absent = not (self.root / RECORD).exists()
        # Act
        self._switch(OLD)
        # Assert
        assert (assert_absent, self._mode()) == (True, 0o660)

    def test_a_new_record_is_in_the_folder_s_group(self):
        # Arrange: as a migrated data folder is (2770)
        self.root.chmod(0o2770)
        # Act
        self._switch(OLD)
        # Assert
        assert (self.root / RECORD).stat().st_gid == self.root.stat().st_gid

    def test_a_version_that_is_not_kept_is_refused(self):
        # Arrange
        self._record(NEW)
        # Act
        answer = self._switch("sac-scitex-gone")
        # Assert
        assert (answer.status_code, answer.json()["code"]) == (
            422,
            "hub.image_version_not_kept",
        )

    def test_a_refused_version_changes_nothing(self):
        # Arrange
        self._record(NEW)
        # Act
        self._switch("../../etc/passwd")
        # Assert
        assert self._recorded()["container"]["version"] == NEW

    def test_a_reader_cannot_switch(self):
        # Arrange
        self._record(NEW)
        # Act
        answer = self._switch(OLD, self.reader)
        # Assert
        assert answer.status_code == 403

    def test_a_record_linked_out_of_the_project_is_not_followed(self):
        # Arrange
        outside = self.base / "outside.yaml"
        outside.write_text("secret: 1\n")
        (self.root / RECORD).parent.mkdir(parents=True)
        (self.root / RECORD).symlink_to(outside)
        # Act
        self._switch(OLD)
        # Assert
        assert outside.read_text() == "secret: 1\n"

    # --- the project's settings page ----------------------------------------

    def _page(self):
        client = Client()
        client.force_login(self.owner)
        return client

    def test_the_settings_page_shows_the_project_s_image_id(self):
        # Arrange
        self._record(OLD)
        # Act
        page = self._page().get("/iv-owner/lab/settings/").content.decode()
        # Assert
        assert f'<option value="{OLD}" selected>' in page

    def test_the_settings_page_switches_the_version(self):
        # Arrange
        self._record(NEW)
        # Act
        self._page().post(
            "/iv-owner/lab/settings/",
            {"action": "update_environment", "image_version": OLD},
        )
        # Assert
        assert self._recorded()["container"]["version"] == OLD

    def test_saving_an_empty_choice_writes_no_version(self):
        # Arrange
        self._record("")
        # Act
        self._page().post(
            "/iv-owner/lab/settings/",
            {"action": "update_environment", "image_version": ""},
        )
        # Assert
        assert self._recorded()["container"]["version"] == ""
