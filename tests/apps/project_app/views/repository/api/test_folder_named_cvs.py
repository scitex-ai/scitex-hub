"""A folder "CVs" is a researcher's folder; only real CVS metadata is hidden.

Real folders in a real project, and requests through the URLconf.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project
from apps.infra.project_app.services import project_archive
from apps.infra.project_app.services.filesystem.permissions import (
    in_vcs_metadata,
)
from apps.infra.project_app.services.project_tree_ui import project_is_empty

pytestmark = pytest.mark.django_db

API = "/cv-owner/lab/api/files"
ORDINARY = ["CVs", "cvs", "Cvs", "CVS"]


@pytest.fixture
def lab(tmp_path):
    owner = User.objects.create_user("cv-owner", "cv@example.org", password="x")
    with override_settings(BASE_DIR=tmp_path):
        project = Project.objects.create(name="lab", slug="lab", owner=owner)
        project.get_local_path().mkdir(parents=True, exist_ok=True)
        yield project


@pytest.fixture
def root(lab):
    return lab.get_local_path()


@pytest.fixture
def client(lab):
    client = Client()
    client.force_login(lab.owner)
    return client


def _folder(root, name, *files):
    folder = root / name
    folder.mkdir()
    for file in files or ("suzuki.txt",):
        (folder / file).write_text("text")
    return folder


def _metadata(root):
    return _folder(root, "CVS", "Entries", "Root", "Repository")


def _post(client, action, **body):
    return client.post(
        f"{API}/{action}/", json.dumps(body), content_type="application/json"
    ).status_code


def _in_tree(client, name):
    data = client.get("/cv-owner/lab/api/file-tree/").json()
    entries = data.get("tree") or data.get("treeData") or []
    return name in [entry["name"] for entry in entries]


def _listed(lab, name):
    """Whether /api/v1/hub/files lists it."""
    _row, raw = APIKey.create_key(lab.owner, "cv", scopes=["hub:*:write"])
    answer = Client().get(
        "/api/v1/hub/files",
        {"project": "cv-owner/lab"},
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )
    return name in [entry["path"] for entry in answer.json()["data"]]


@pytest.mark.parametrize("name", ORDINARY)
def test_an_ordinary_folder_is_visible_everywhere(lab, client, root, name):
    # Arrange
    _folder(root, name)
    # Act
    page = client.get("/cv-owner/lab/?view=repository").content.decode()
    # Assert
    assert (
        _in_tree(client, name),
        _listed(lab, name),
        f"{name}</" in page or f"/{name}/" in page,
        [arc for _path, arc in project_archive.members(root)],
        project_is_empty(lab),
    ) == (True, True, True, [f"{name}/suzuki.txt"], False)


@pytest.mark.parametrize("name", ORDINARY)
def test_an_ordinary_folder_is_worked_in(client, root, name):
    # Arrange
    folder = _folder(root, name)
    file = SimpleUploadedFile("sato.txt", b"cv")
    # Act
    answers = [
        client.post(f"{API}/upload/", {"file": file, "path": f"{name}/"}).status_code,
        _post(client, "rename", old_path=f"{name}/sato.txt", new_name="ito.txt"),
        client.get(f"/cv-owner/lab/blob/{name}/ito.txt?mode=raw").status_code,
        client.get(f"/cv-owner/lab/{name}/").status_code,
        _post(client, "delete", path=f"{name}/ito.txt"),
    ]
    # Assert
    assert (answers, [p.name for p in folder.iterdir()]) == ([200] * 5, ["suzuki.txt"])


@pytest.mark.parametrize("name", ORDINARY)
def test_an_ordinary_folder_is_made_renamed_and_deleted(client, root, name):
    # Arrange
    steps = [
        ("create", {"path": name, "type": "directory"}),
        ("rename", {"old_path": name, "new_name": "people"}),
        ("rename", {"old_path": "people", "new_name": name}),
        ("delete", {"path": name}),
    ]
    # Act
    answers = [_post(client, action, **body) for action, body in steps]
    # Assert
    assert (answers, (root / name).exists()) == ([200] * 4, False)


def test_real_cvs_metadata_is_hidden_as_before(lab, client, root):
    # Arrange
    _metadata(root)
    # Act
    seen = _in_tree(client, "CVS"), _listed(lab, "CVS"), project_archive.members(root)
    # Assert
    assert (seen, project_is_empty(lab)) == ((False, False, []), True)


def test_real_cvs_metadata_is_neither_read_nor_changed(client, root):
    # Arrange
    folder = _metadata(root)
    file = SimpleUploadedFile("x", b"x")
    # Act
    answers = [
        client.get("/cv-owner/lab/blob/CVS/Root?mode=raw").status_code,
        client.get("/cv-owner/lab/CVS/").status_code,
        client.post(f"{API}/upload/", {"file": file, "path": "CVS/"}).status_code,
        _post(client, "create", path="CVS/new"),
        _post(client, "rename", old_path="CVS/Root", new_name="x"),
        _post(client, "delete", path="CVS"),
    ]
    # Assert
    assert (answers, sorted(p.name for p in folder.iterdir())) == (
        [404, 404, 400, 400, 400, 400],
        ["Entries", "Repository", "Root"],
    )


@pytest.mark.parametrize("there", [True, False])
def test_the_answer_does_not_tell_what_a_neighbour_has(root, there):
    # Arrange
    neighbour = root.parent / "neighbour"
    neighbour.mkdir()
    if there:
        _metadata(neighbour)
    # Act
    answer = in_vcs_metadata(root, "a/../../neighbour/CVS/../../lab/x")
    # Assert
    assert answer is False
