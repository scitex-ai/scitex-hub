"""hub.projects.create builds the same project as the page /new/."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.project_creation import user_project_path
from apps.infra.project_app.services.project_readiness import is_preparing

API = "/api/v1/hub/projects"


@pytest.fixture
def user(db):
    account = User.objects.create_user(username=f"same-{uuid.uuid4().hex[:8]}")
    yield account
    shutil.rmtree(
        Path(settings.BASE_DIR) / "data/users" / account.username, ignore_errors=True
    )


def _by_the_api(user, name, **more):
    _row, key = APIKey.create_key(user, name, scopes=["hub:projects:write"])
    return Client().post(
        API,
        json.dumps({"name": name, **more}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {key}",
        HTTP_IDEMPOTENCY_KEY=uuid.uuid4().hex,
    )


def _by_the_page(user, name):
    client = Client()
    client.force_login(user)
    fields = {"init_type": "template", "template_type": "minimal"}
    return client.post(
        "/new/", {"name": name, "description": "", "visibility": "private", **fields}
    )


def _files(user, name) -> set[str]:
    root = Path(user_project_path(user, name))
    found = (path.relative_to(root) for path in root.rglob("*") if path.is_file())
    # Git's own objects, the store and the record of the example's run (its folder
    # is named after the time) differ from project to project.
    own = (".git", "clew", "_out/")
    return {str(p) for p in found if not any(part in f"{p}/" for part in own)}


def test_the_same_files_as_from_the_page(user):
    # Arrange
    _by_the_page(user, "from-the-page")
    # Act
    _by_the_api(user, "from-the-api")
    # Assert
    page, api = _files(user, "from-the-page"), _files(user, "from-the-api")
    assert (api ^ page, any(name.startswith("data/") for name in api)) == (set(), True)


def test_the_project_is_ready_when_its_last_step_has_run(user):
    # Arrange
    name = "ready"
    # Act
    _by_the_api(user, name)
    # Assert
    assert not is_preparing(Project.objects.get(owner=user, name=name))


def test_without_samples_data_holds_no_example(user):
    # Arrange
    name = "own-sources"
    # Act
    _by_the_api(user, name, samples=False)
    # Assert
    assert "data/sample.csv" not in _files(user, name)


def test_blank_leaves_the_template_out(user):
    # Arrange
    name = "bare"
    # Act
    _by_the_api(user, name, template="blank")
    # Assert
    assert not (Path(user_project_path(user, name)) / "scripts").exists()


def test_a_folder_without_a_project_is_kept_and_out_of_the_way(user):
    # Arrange
    folder = Path(user_project_path(user, "again"))
    folder.mkdir(parents=True)
    (folder / "only-copy.txt").write_text("work")
    # Act
    answer = _by_the_api(user, "again")
    # Assert
    kept = [p.read_text() for p in folder.parent.parent.rglob("only-copy.txt")]
    assert (answer.status_code, kept, "data/sample.csv" in _files(user, "again")) == (
        201,
        ["work"],
        True,
    )


def test_the_answer_says_how_to_open_it_in_an_app(user):
    # Arrange
    name = "opens"
    # Act
    data = _by_the_api(user, name, template="blank").json()["data"]
    # Assert
    address = data["app_url_template"].format(app="writer")
    assert address == f"/apps/writer/?project={user.username}/opens"


# EOF
