"""FileVault: an upload replaces, unless the request says otherwise."""

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.infra.platform_app.services.filevault import FileVault
from apps.infra.platform_app.services.filevault.storage import FileVaultError
from apps.infra.project_app.models import Project

pytestmark = pytest.mark.django_db


@pytest.fixture
def vault(settings, tmp_path):
    settings.BASE_DIR = tmp_path
    owner = User.objects.create_user("fv-names", password="x")
    project = Project.objects.create(slug="lab", owner=owner, name="lab")
    root = tmp_path / "data" / "users" / "fv-names" / "proj" / "lab"
    root.mkdir(parents=True, exist_ok=True)
    vault = FileVault("notes", project, owner)
    vault.save("out/a.csv", b"first")
    return vault


def _post(vault, query=""):
    client = Client()
    client.force_login(vault.user)
    url = reverse("platform_api:filevault_file", args=["notes", "out/a.csv"])
    return client.post(
        f"{url}?project=lab{query}", b"second", content_type="application/octet-stream"
    )


def test_an_upload_replaces_as_before_and_says_so(vault):
    # Arrange
    expected = (201, "out/a.csv", True, b"second")
    # Act
    answer = _post(vault)
    # Assert
    data = answer.json()
    assert (
        answer.status_code,
        data["path"],
        data["replaced"],
        vault.read("out/a.csv", binary=True),
    ) == expected


def test_refuse_names_the_file_that_is_there(vault):
    # Arrange
    query = "&on_conflict=refuse"
    # Act
    answer = _post(vault, query)
    # Assert
    assert (
        answer.status_code,
        answer.json()["conflicts"],
        vault.read("out/a.csv", binary=True),
    ) == (409, ["out/a.csv"], b"first")


def test_keep_both_answers_the_final_path(vault):
    # Arrange
    query = "&on_conflict=keep_both"
    # Act
    data = _post(vault, query).json()
    # Assert
    assert (
        data["path"],
        data["replaced"],
        vault.read("out/a (2).csv", binary=True),
        vault.read("out/a.csv", binary=True),
    ) == ("out/a (2).csv", False, b"second", b"first")


def test_an_unknown_choice_saves_nothing(vault):
    # Arrange
    query = "&on_conflict=overwrite"
    # Act
    answer = _post(vault, query)
    # Assert
    assert (answer.status_code, vault.read("out/a.csv", binary=True)) == (400, b"first")


@pytest.mark.parametrize("path", [".git/config", "a/GIT~1/config"])
def test_nothing_is_saved_in_a_git_folder(vault, path):
    # Arrange
    refused = False
    # Act
    try:
        vault.save(path, b"x")
    except FileVaultError:
        refused = True
    # Assert
    assert refused
