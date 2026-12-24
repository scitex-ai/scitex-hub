"""/api/v1/hub/files: a program reads and edits a project's files as JSON.

Every call goes over HTTP through the Hub's full middleware and URLconf, with
real users, a real project and membership rows, real API keys and a real
project directory under a temporary ``BASE_DIR``: no handler is called
directly.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.services import grades

API = "/api/v1/hub/files"
PROJECT = "hf-owner/lab"
PASSWORD = "TestPass123!"  # pragma: allowlist secret


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


class HubFilesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="hf-owner", password=PASSWORD)
        cls.reader = User.objects.create_user(username="hf-reader", password=PASSWORD)
        cls.stranger = User.objects.create_user(username="hf-out", password=PASSWORD)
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
        self.root = Path(tmp.name) / "data" / "users" / "hf-owner" / "proj" / "lab"
        (self.root / "data").mkdir(parents=True)
        (self.root / "data" / "raw.csv").write_text("a,b\n1,2\n")
        (self.root / "README.md").write_text("# lab\n")
        (self.root / ".mcp.json").write_text("{}")
        self.client = Client()
        self.writer = self._token(self.owner, ["hub:files:write"])

    def _token(self, user, scopes):
        _row, raw = APIKey.create_key(user, "files", scopes=scopes)
        return raw

    def _full(self):
        """A key that may also set grades (``hub_api._full_rights``)."""
        return self._token(self.owner, ["*"])

    def _get(self, path, raw=None, **params):
        return self.client.get(
            API + path, {"project": PROJECT, **params}, **_auth(raw or self.writer)
        )

    def _send(self, method, path, data, raw=None, key="k-1"):
        return getattr(self.client, method)(
            API + path,
            json.dumps({"project": PROJECT, **data}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
            **_auth(raw or self.writer),
        )

    # -- read ----------------------------------------------------------------

    def test_list_shows_top_level_entries_sorted_without_hidden_ones(self):
        # Arrange
        expected = [("README.md", "file"), ("data", "directory")]
        # Act
        response = self._get("")
        rows = [(r["id"], r["kind"]) for r in response.json()["data"]]
        # Assert
        assert (response.status_code, rows) == (200, expected)

    def test_each_listed_entry_carries_its_material_grade(self):
        # Arrange
        (self.root / ".scitex").mkdir()
        (self.root / ".scitex" / "grades.yaml").write_text(
            "grades:\n  - path: data/\n    grade: confidential\n"
        )
        # Act
        response = self._get("")
        rows = [(r["path"], r["grade"]) for r in response.json()["data"]]
        # Assert
        assert rows == [
            (".scitex", "internal"),
            ("README.md", "internal"),
            ("data", "confidential"),
        ]

    def test_grading_a_folder_grades_what_is_inside(self):
        # Arrange
        # Act
        self._send("post", "/data/grade", {"grade": "confidential"}, raw=self._full())
        response = self._get("/data~raw.csv")
        # Assert
        assert response.json()["data"]["grade"] == "confidential"

    def test_the_signed_in_owner_grades_a_file_from_the_browser(self):
        # Arrange: the file tree's menu calls it with the session, no token.
        page = Client(enforce_csrf_checks=False)
        page.force_login(self.owner)
        # Act
        response = page.post(
            API + "/README.md/grade",
            json.dumps({"project": PROJECT, "grade": "public"}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="k-browser",
        )
        # Assert
        assert (response.status_code, response.json()["data"]["grade"]) == (
            200,
            "public",
        )

    def test_a_reader_may_not_grade_a_file(self):
        # Arrange
        raw = self._token(self.reader, ["hub:files:write"])
        # Act
        response = self._send("post", "/README.md/grade", {"grade": "public"}, raw=raw)
        # Assert
        assert response.status_code == 403

    def test_grading_waits_for_a_broken_grades_file_to_be_fixed(self):
        # Arrange
        (self.root / ".scitex").mkdir()
        (self.root / ".scitex" / "grades.yaml").write_text("grades: [")
        # Act
        response = self._send("post", "/README.md/grade", {"grade": "public"}, raw=self._full())
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            409,
            "hub.grades_file_invalid",
        )

    def test_recursive_list_under_a_prefix_writes_ids_with_tildes(self):
        # Arrange
        (self.root / "data" / "sub").mkdir()
        (self.root / "data" / "sub" / "x.txt").write_text("x")
        # Act
        response = self._get("", prefix="data", recursive="true")
        rows = [(r["id"], r["path"], r["size_bytes"]) for r in response.json()["data"]]
        # Assert
        assert rows == [
            ("data~raw.csv", "data/raw.csv", 8),
            ("data~sub", "data/sub", None),
            ("data~sub~x.txt", "data/sub/x.txt", 1),
        ]

    def test_listing_one_file_gives_that_file(self):
        # Arrange
        path = "data/raw.csv"
        # Act
        response = self._get("", prefix=path)
        # Assert
        assert [(r["id"], r["path"]) for r in response.json()["data"]] == [
            ("data~raw.csv", path)
        ]

    def test_listing_what_does_not_exist_is_not_found(self):
        # Arrange
        path = "data/no-such.csv"
        # Act
        response = self._get("", prefix=path)
        # Assert
        assert response.status_code == 404

    def test_get_returns_metadata_and_a_working_download_url(self):
        # Arrange
        file_id = "data~raw.csv"
        # Act
        data = self._get(f"/{file_id}").json()["data"]
        download = Client().get(data["download_url"])
        body = b"".join(download.streaming_content)
        # Assert
        assert (
            data["path"],
            data["kind"],
            data["download_url"].startswith(f"{settings.SITE_URL}/signed/files/"),
            download.status_code,
            body,
        ) == ("data/raw.csv", "file", True, 200, b"a,b\n1,2\n")

    def _over_mcp(self, name, arguments):
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        answer = self.client.post(
            "/api/v1/mcp",
            json.dumps(message),
            content_type="application/json",
            **_auth(self.writer),
        )
        return answer.json()["result"]["structuredContent"]["data"]

    def test_an_ai_reads_a_small_text_file_over_mcp(self):
        # Arrange
        arguments = {"project": PROJECT, "file_id": "data~raw.csv"}
        # Act
        data = self._over_mcp("hub_files_get", arguments)
        # Assert
        assert (data["content"], data["content_note"]) == ("a,b\n1,2\n", None)

    def test_what_is_no_small_text_is_named_and_not_cut(self):
        # Arrange
        (self.root / "data" / "plot.png").write_bytes(b"\x89PNG\x00\xff")
        (self.root / "data" / "long.txt").write_text("a" * 70_000)
        # Act
        got = [
            self._get(f"/data~{name}").json()["data"]
            for name in ("plot.png", "long.txt")
        ]
        # Assert
        assert [
            (d["content"], bool(d["content_note"]), bool(d["download_url"]))
            for d in got
        ] == [(None, True, True)] * 2

    def test_a_file_of_the_highest_grade_is_not_put_into_an_answer(self):
        # Arrange
        grades.set_grade(self.root, "data/raw.csv", grades.highest())
        # Act
        data = self._get("/data~raw.csv").json()["data"]
        # Assert
        assert (data["content"], grades.highest() in data["content_note"]) == (
            None,
            True,
        )

    def test_a_tampered_download_token_is_refused(self):
        # Arrange
        url = self._get("/data~raw.csv").json()["data"]["download_url"]
        # Act
        response = Client().get(url[:-2] + ("AA" if not url.endswith("AA") else "BB"))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.not_found",
        )

    def test_path_traversal_in_an_id_is_refused(self):
        # Arrange
        file_id = "..~..~..~..~..~etc~passwd"
        # Act
        response = self._get(f"/{file_id}")
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.not_found",
        )

    def test_path_traversal_in_a_create_path_is_refused(self):
        # Arrange
        body = {"path": "../../escape.txt", "content": "x"}
        # Act
        response = self._send("post", "", body)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "hub.invalid_path",
        )

    # -- write ---------------------------------------------------------------

    def test_create_writes_a_file_and_answers_201_with_location(self):
        # Arrange
        body = {"path": "notes/plan.md", "content": "# plan\n"}
        # Act
        response = self._send("post", "", body)
        # Assert
        assert (
            response.status_code,
            response["Location"],
            response.json()["data"]["id"],
            (self.root / "notes" / "plan.md").read_text(),
        ) == (201, f"{API}/notes~plan.md", "notes~plan.md", "# plan\n")

    def test_create_makes_a_directory_when_kind_is_directory(self):
        # Arrange
        body = {"path": "figures", "kind": "directory"}
        # Act
        response = self._send("post", "", body)
        # Assert
        assert (
            response.status_code,
            response.json()["data"]["kind"],
            (self.root / "figures").is_dir(),
        ) == (201, "directory", True)

    def test_create_on_an_existing_path_is_a_conflict(self):
        # Arrange
        body = {"path": "README.md", "content": "overwrite"}
        # Act
        response = self._send("post", "", body)
        # Assert
        assert (
            response.status_code,
            response.json()["code"],
            (self.root / "README.md").read_text(),
        ) == (409, "hub.file_exists", "# lab\n")

    def test_update_replaces_the_file_content(self):
        # Arrange
        body = {"content": "x,y\n"}
        # Act
        response = self._send("patch", "/data~raw.csv", body)
        # Assert
        assert (
            response.status_code,
            response.json()["data"]["size_bytes"],
            (self.root / "data" / "raw.csv").read_text(),
        ) == (200, 4, "x,y\n")

    def test_update_of_an_absent_file_is_not_found(self):
        # Arrange
        body = {"content": "x"}
        # Act
        response = self._send("patch", "/nope.txt", body)
        # Assert
        assert response.status_code == 404

    def test_delete_removes_the_file_and_answers_204(self):
        # Arrange
        target = self.root / "README.md"
        # Act
        response = self._send("delete", "/README.md", {}, key="del-1")
        # Assert
        assert (response.status_code, target.exists()) == (204, False)

    def test_move_renames_and_returns_the_new_metadata(self):
        # Arrange
        body = {"to_path": "data/clean.csv"}
        # Act
        response = self._send("post", "/data~raw.csv/move", body)
        # Assert
        assert (
            response.status_code,
            response.json()["data"]["id"],
            (self.root / "data" / "raw.csv").exists(),
            (self.root / "data" / "clean.csv").read_text(),
        ) == (200, "data~clean.csv", False, "a,b\n1,2\n")

    def test_copy_keeps_the_source_and_writes_the_target(self):
        # Arrange
        body = {"to_path": "backup/raw.csv"}
        # Act
        response = self._send("post", "/data~raw.csv/copy", body)
        # Assert
        assert (
            response.status_code,
            response.json()["data"]["id"],
            (self.root / "data" / "raw.csv").exists(),
            (self.root / "backup" / "raw.csv").read_text(),
        ) == (200, "backup~raw.csv", True, "a,b\n1,2\n")

    def test_move_onto_an_existing_target_is_a_conflict(self):
        # Arrange
        body = {"to_path": "README.md"}
        # Act
        response = self._send("post", "/data~raw.csv/move", body)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            409,
            "hub.file_exists",
        )

    # -- access --------------------------------------------------------------

    def test_a_read_only_member_reads_but_cannot_write(self):
        # Arrange
        raw = self._token(self.reader, ["*"])
        # Act
        read = self._get("/README.md", raw=raw)
        write = self._send("post", "", {"path": "r.txt", "content": "x"}, raw=raw)
        # Assert
        assert (
            read.status_code,
            write.status_code,
            write.json()["code"],
            (self.root / "r.txt").exists(),
        ) == (200, 403, "api.forbidden", False)

    def test_a_non_member_gets_not_found(self):
        # Arrange
        raw = self._token(self.stranger, ["*"])
        # Act
        response = self._get("/README.md", raw=raw)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.unknown_project",
        )

    def test_a_read_scoped_token_cannot_create(self):
        # Arrange
        raw = self._token(self.owner, ["hub:files:read"])
        # Act
        response = self._send("post", "", {"path": "s.txt"}, raw=raw)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            403,
            "api.insufficient_scope",
        )

    def test_the_file_tree_shows_each_entrys_grade(self):
        # Arrange: data/ is graded confidential; README.md keeps the default.
        self._send("post", "/data/grade", {"grade": "confidential"}, raw=self._full())
        self.client.force_login(self.owner)
        # Act
        tree = self.client.get("/hf-owner/lab/api/file-tree/").json()
        # Assert
        grades = {item["path"]: item["grade"] for item in tree["tree"]}
        assert (grades["data"], grades["README.md"]) == ("confidential", "internal")

    def test_a_legacy_file_route_still_answers_with_a_successor_link(self):
        # Arrange
        self.client.force_login(self.owner)
        # Act
        response = self.client.get("/hf-owner/lab/api/file-tree/")
        # Assert
        assert (response.status_code, "/api/v1/hub/files" in response["Link"]) == (
            200,
            True,
        )
