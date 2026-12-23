"""A project that holds a key does not become public (operator, uid 3685).

Real projects on disk with real git repositories; no key here is a real one,
and each is put together at run time.
"""

import subprocess

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings

from apps.infra.project_app.models import KeyFinding, Project
from apps.infra.project_app.services import publish_check
from apps.infra.project_app.services.publish_check import KeysInProject, NotChecked

pytestmark = pytest.mark.django_db

KEY = "gh" + "p_" + "aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbCdE"


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def project(tmp_path):
    owner = User.objects.create_user("key-owner", password="x")
    with override_settings(BASE_DIR=tmp_path):
        row = Project.objects.create(name="paper", owner=owner)
        root = row.get_local_path()
        root.mkdir(parents=True, exist_ok=True)
        if not (root / ".git").exists():
            _git(root, "init", "-q")
        _git(root, "config", "user.email", "a@example.org")
        _git(root, "config", "user.name", "a")
        (root / "notes.md").write_text("Nothing secret.\n")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "one")
        yield Project.objects.get(pk=row.pk)


def _publish(project):
    project.visibility = "public"
    project.save()
    return Project.objects.get(pk=project.pk).visibility


def test_a_project_without_keys_becomes_public(project):
    # Arrange
    # Act
    visibility = _publish(project)
    # Assert
    assert visibility == "public"


def test_a_key_in_a_file_stops_it(project):
    # Arrange
    (project.get_local_path() / "run.py").write_text(f"x = 1\ntoken = '{KEY}'\n")
    # Act
    with pytest.raises(KeysInProject) as refused:
        _publish(project)
    # Assert
    assert "run.py, line 2" in refused.value.messages[0]


def test_the_message_does_not_hold_the_key(project):
    # Arrange
    (project.get_local_path() / "run.py").write_text(KEY)
    # Act
    with pytest.raises(KeysInProject) as refused:
        _publish(project)
    # Assert
    assert KEY[4:20] not in repr(refused.value) + repr(refused.value.found)


def test_a_key_in_an_earlier_version_stops_it(project):
    # Arrange
    root = project.get_local_path()
    (root / "old.env").write_text(KEY)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "oops")
    _git(root, "rm", "-q", "old.env")
    _git(root, "commit", "-q", "-m", "removed")
    # Act
    with pytest.raises(KeysInProject) as refused:
        _publish(project)
    # Assert
    assert [s.path for s in refused.value.found] == ["old.env"]


def test_it_stays_private_in_the_database(project):
    # Arrange
    (project.get_local_path() / "run.py").write_text(KEY)
    # Act
    with pytest.raises(KeysInProject):
        _publish(project)
    # Assert
    assert Project.objects.get(pk=project.pk).visibility == "private"


def test_an_unreadable_history_is_not_published(project):
    # Arrange
    (project.get_local_path() / ".git" / "HEAD").write_text("broken")
    # Act
    # Assert
    with pytest.raises(NotChecked):
        publish_check.check_before_public(project)


def test_a_private_project_with_a_key_can_be_saved(project):
    # Arrange
    (project.get_local_path() / "run.py").write_text(KEY)
    project.description = "new words"
    # Act
    project.save()
    # Assert
    assert Project.objects.get(pk=project.pk).description == "new words"


def _send(client, project, **fields):
    url = f"/{project.owner.username}/{project.slug}/settings/"
    return client.post(url, {"action": "update_visibility", "visibility": "public", **fields}, follow=True)


@pytest.fixture
def client(project):
    client = Client()
    client.force_login(project.owner)
    return client


def test_the_page_names_the_place_and_offers_the_answer(project, client):
    # Arrange
    (project.get_local_path() / "run.py").write_text(KEY)
    # Act
    page = _send(client, project).content.decode()
    # Assert
    assert ("run.py" in page, 'name="finding"' in page) == (True, True)


def test_its_owner_can_say_that_the_key_is_not_real(project, client):
    # Arrange
    (project.get_local_path() / "run.py").write_text(KEY)
    # Act
    _send(client, project)
    finding = KeyFinding.objects.get().pk
    client.post(
        f"/{project.owner.username}/{project.slug}/settings/keys/",
        {"finding": finding},
    )
    _send(client, project)
    # Assert
    assert Project.objects.get(pk=project.pk).visibility == "public"
