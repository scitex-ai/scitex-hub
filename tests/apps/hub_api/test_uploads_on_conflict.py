"""/api/v1/hub/uploads: what happens to a file that is there, and what is said.

Real users, API keys and project directory; every step is an HTTP request.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project

pytestmark = pytest.mark.django_db

API = "/api/v1/hub/uploads"
FILES = "/api/v1/hub/files"


class _Hub:
    """The API as an AI agent calls it, on the project ``root``."""

    def __init__(self, owner, root):
        _row, raw = APIKey.create_key(owner, "agent", scopes=["hub:*:write"])
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {raw}"}
        self.root = root
        self.calls = 0

    def post(self, url, **body):
        self.calls += 1
        return Client().post(
            url,
            json.dumps({"project": "agent-owner/lab", **body}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=f"call-{self.calls}",
            **self.auth,
        )

    def reserve(self, path="S01.pdf", **more):
        return self.post(API, path=path, size_bytes=3, **more)

    def put(self, upload):
        return Client().put(
            upload["upload_url"], b"new", content_type="application/octet-stream"
        )

    def state(self, upload):
        answer = Client().get(
            f"{API}/{upload['id']}", {"project": "agent-owner/lab"}, **self.auth
        )
        data = answer.json()["data"]
        return data["state"], data["path"], data["replaced"]


@pytest.fixture
def hub(tmp_path):
    owner = User.objects.create_user("agent-owner", password="x")
    with override_settings(BASE_DIR=tmp_path):
        project = Project.objects.create(slug="lab", owner=owner, name="lab")
        root = project.get_local_path()
        root.mkdir(parents=True, exist_ok=True)
        (root / "S01.pdf").write_bytes(b"first")
        yield _Hub(owner, root)


def test_without_a_choice_the_file_is_replaced_and_the_answer_says_so(hub):
    # Arrange
    upload = hub.reserve().json()["data"]
    # Act
    data = hub.put(upload).json()["data"]
    # Assert
    assert (
        upload["replaced"],
        data["replaced"],
        hub.state(upload),
        (hub.root / "S01.pdf").read_bytes(),
    ) == (None, True, ("completed", "S01.pdf", True), b"new")


def test_a_new_file_is_not_called_replaced(hub):
    # Arrange
    upload = hub.reserve("new.txt").json()["data"]
    # Act
    data = hub.put(upload).json()["data"]
    # Assert
    assert data["replaced"] is False


def test_refuse_is_answered_before_the_bytes_are_sent(hub):
    # Arrange
    expected = (409, "hub.file_exists")
    # Act
    answer = hub.reserve(on_conflict="refuse")
    # Assert
    assert (answer.status_code, answer.json()["code"]) == expected


def test_refuse_holds_when_the_name_is_taken_meanwhile(hub):
    # Arrange
    upload = hub.reserve("late.txt", on_conflict="refuse").json()["data"]
    (hub.root / "late.txt").write_bytes(b"theirs")
    # Act
    answer = hub.put(upload)
    # Assert
    assert (
        answer.status_code,
        answer.json()["code"],
        (hub.root / "late.txt").read_bytes(),
    ) == (409, "hub.file_exists", b"theirs")


def test_keep_both_tells_the_final_path(hub):
    # Arrange
    upload = hub.reserve(on_conflict="keep_both").json()["data"]
    # Act
    data = hub.put(upload).json()["data"]
    # Assert
    assert (
        data["path"],
        hub.state(upload),
        (hub.root / "S01.pdf").read_bytes(),
    ) == ("S01 (2).pdf", ("completed", "S01 (2).pdf", False), b"first")


def test_an_unknown_choice_is_refused(hub):
    # Arrange
    choice = "overwrite"
    # Act
    answer = hub.reserve(on_conflict=choice)
    # Assert
    assert answer.status_code == 400


@pytest.mark.parametrize(
    ("url", "body"),
    [
        (API, {"path": "git~1/x", "size_bytes": 1}),
        (API, {"path": ".git./x", "size_bytes": 1}),
        (FILES, {"path": ".git/x"}),
        (FILES, {"path": "GIT~1"}),
        (f"{FILES}/S01.pdf/move", {"to_path": ".git /x"}),
        (f"{FILES}/S01.pdf/copy", {"to_path": "a/git~1/x"}),
    ],
)
def test_the_api_changes_nothing_inside_the_git_folder(hub, url, body):
    # Arrange
    before = sorted(p.name for p in hub.root.iterdir())
    # Act
    answer = hub.post(url, **body)
    # Assert
    assert (
        answer.status_code,
        answer.json()["code"],
        sorted(p.name for p in hub.root.iterdir()),
    ) == (400, "hub.invalid_path", before)
