"""Who can see something is changed on the site, or with a key with full rights."""

from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.accounts_app.services.api_key_scope_choices import (
    ASSISTANT_WRITES,
    access_choices,
)
from apps.infra.project_app.models import Project

pytestmark = pytest.mark.django_db

PASSWORD = "TestPass123!"  # pragma: allowlist secret
ASSISTANT = ["*:read", *ASSISTANT_WRITES]
PROJECTS, FILES = "/api/v1/hub/projects", "/api/v1/hub/files"


@pytest.fixture
def owner():
    return User.objects.create_user(username="rights-owner", password=PASSWORD)


@pytest.fixture
def lab(owner):
    return Project.objects.create(
        name="lab", slug="lab", owner=owner, visibility="private", description="d"
    )


@pytest.fixture
def files(lab, tmp_path):
    """A file in a folder graded confidential, and an ungraded folder beside it."""
    from apps.infra.project_app.services import grades

    root = tmp_path / "data" / "users" / "rights-owner" / "proj" / "lab"
    for name in ("secret/patients.csv", "open/notes.md"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("text")
    grades.set_grade(root, "secret", "confidential")
    with override_settings(BASE_DIR=tmp_path):
        yield root


def _call(user, scopes, method, url, body):
    _row, raw = APIKey.create_key(user, "k", scopes=scopes)
    return getattr(Client(), method)(
        url,
        json.dumps(body),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k-1",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )


def _refused(response) -> bool:
    return (response.status_code, response.json().get("code")) == (
        403,
        "hub.full_rights_needed",
    )


@pytest.mark.parametrize(
    "scopes", [ASSISTANT, ["hub:projects:write"], ["*:write"], ["project:write"]]
)
def test_a_key_without_full_rights_cannot_publish_a_project(owner, lab, scopes):
    # Arrange
    url = f"{PROJECTS}/rights-owner~lab"
    # Act
    response = _call(owner, scopes, "patch", url, {"visibility": "public"})
    lab.refresh_from_db()
    # Assert
    assert (_refused(response), lab.visibility) == (True, "private")


def test_a_key_without_full_rights_cannot_make_a_public_project_private(owner, lab):
    # Arrange
    Project.objects.filter(pk=lab.pk).update(visibility="public")
    url = f"{PROJECTS}/rights-owner~lab"
    # Act
    response = _call(owner, ASSISTANT, "patch", url, {"visibility": "private"})
    # Assert
    assert _refused(response)


def test_the_refusal_says_what_to_do(owner, lab):
    # Arrange
    url = f"{PROJECTS}/rights-owner~lab"
    # Act
    response = _call(owner, ASSISTANT, "patch", url, {"visibility": "public"})
    # Assert
    assert response.json()["detail"] == (
        "This key may not change who can see the project. Do it on the site, or use "
        "a key with full rights."
    )


def test_a_key_with_full_rights_publishes_a_project(owner, lab):
    # Arrange
    url = f"{PROJECTS}/rights-owner~lab"
    # Act
    response = _call(owner, ["*"], "patch", url, {"visibility": "public"})
    lab.refresh_from_db()
    # Assert
    assert (response.status_code, lab.visibility) == (200, "public")


def test_the_signed_in_owner_publishes_a_project(owner, lab):
    # Arrange
    page = Client()
    page.force_login(owner)
    # Act
    page.generic(
        "PATCH",
        f"{PROJECTS}/rights-owner~lab",
        json.dumps({"visibility": "public"}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k-1",
    )
    lab.refresh_from_db()
    # Assert
    assert lab.visibility == "public"


def test_an_assistant_key_still_changes_the_description(owner, lab):
    # Arrange
    body = {"description": "new", "visibility": "private"}
    # Act
    _call(owner, ASSISTANT, "patch", f"{PROJECTS}/rights-owner~lab", body)
    lab.refresh_from_db()
    # Assert
    assert (lab.description, lab.visibility) == ("new", "private")


@pytest.mark.parametrize("url", [PROJECTS, "/api/project/create/"])
def test_an_assistant_key_cannot_create_a_public_project(owner, url):
    # Arrange
    body = {"name": "open-lab", "visibility": "public"}
    # Act
    response = _call(owner, ASSISTANT, "post", url, body)
    # Assert
    assert (response.status_code, Project.objects.filter(name="open-lab").exists()) == (
        403,
        False,
    )


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", "/secret/grade", {"grade": "public"}),
        ("post", "/open/grade", {"grade": "confidential"}),
        ("patch", "/.scitex~grades.yaml", {"content": "grades: {}\n"}),
        ("delete", "/.scitex~grades.yaml", {}),
        ("delete", "/.scitex", {}),
        ("post", "/.scitex~grades.yaml/move", {"to_path": "open/old.yaml"}),
        ("post", "/secret~patients.csv/move", {"to_path": "open/patients.csv"}),
        ("post", "/secret~patients.csv/copy", {"to_path": "open/patients.csv"}),
    ],
)
def test_an_assistant_key_changes_no_grade(owner, files, method, path, body):
    # Arrange
    from apps.infra.project_app.services import grades

    before = (files / ".scitex" / "grades.yaml").read_text()
    # Act
    response = _call(
        owner, ASSISTANT, method, FILES + path, {"project": "rights-owner/lab", **body}
    )
    # Assert
    assert (
        _refused(response),
        (files / ".scitex" / "grades.yaml").read_text(),
        grades.grade_of(files, "secret/patients.csv"),
        (files / "open" / "patients.csv").exists(),
    ) == (True, before, "confidential", False)


def test_an_assistant_key_cannot_upload_a_grades_file(owner, files):
    # Arrange
    body = {
        "project": "rights-owner/lab",
        "path": ".scitex/grades.yaml",
        "size_bytes": 9,
    }
    # Act
    response = _call(owner, ASSISTANT, "post", "/api/v1/hub/uploads", body)
    # Assert
    assert _refused(response)


def test_an_assistant_key_moves_a_file_that_keeps_its_grade(owner, files):
    # Arrange
    body = {"project": "rights-owner/lab", "to_path": "open/later.md"}
    # Act
    response = _call(owner, ASSISTANT, "post", f"{FILES}/open~notes.md/move", body)
    # Assert
    assert (response.status_code, (files / "open/later.md").exists()) == (200, True)


def test_a_key_with_full_rights_sets_a_grade(owner, files):
    # Arrange
    body = {"project": "rights-owner/lab", "grade": "confidential"}
    # Act
    response = _call(owner, ["*"], "post", f"{FILES}/open/grade", body)
    # Assert
    assert response.json()["data"]["grade"] == "confidential"


def test_an_assistant_key_cannot_submit_an_app(owner, lab):
    # Arrange
    body = {"project_name": "lab", "manifest": {"name": "lab"}}
    # Act
    response = _call(owner, ASSISTANT, "post", "/api/apps/submit/", body)
    # Assert
    assert (
        response.status_code,
        "may not submit an app" in response.json()["error"],
    ) == (
        403,
        True,
    )


def test_an_assistant_key_cannot_revoke_another_key(owner):
    # Arrange
    other, _raw = APIKey.create_key(owner, "other", scopes=["*"])
    # Act
    response = _call(owner, ASSISTANT, "delete", f"/api/me/token/{other.pk}/", {})
    # Assert
    assert (response.status_code, APIKey.objects.filter(pk=other.pk).exists()) == (
        403,
        True,
    )


def test_a_key_may_revoke_itself(owner):
    # Arrange
    key, raw = APIKey.create_key(owner, "cli", scopes=["publish"])
    # Act
    response = Client().delete(
        f"/api/me/token/{key.pk}/", HTTP_AUTHORIZATION=f"Bearer {raw}"
    )
    # Assert
    assert (response.status_code, APIKey.objects.filter(pk=key.pk).exists()) == (
        204,
        False,
    )


def test_the_key_page_says_that_files_in_a_public_project_are_public(owner):
    # Arrange
    page = Client()
    page.force_login(owner)
    # Act
    shown = page.get("/accounts/settings/api-keys/", follow=True).content.decode()
    # Assert
    assert "Files put into a public project are public at once. Making" in shown


def test_only_the_choice_everything_holds_full_rights(owner):
    # Arrange
    choices = access_choices(owner)
    # Act
    full = [choice.id for choice in choices if "*" in choice.scopes]
    # Assert
    assert full == ["everything"]


# EOF
