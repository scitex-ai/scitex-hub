"""The old project addresses under ``/<user>/<project>/security/`` are gone.

They answer an ordinary 404 to everyone, and a project's own ``security``
folder opens like any other folder.
"""

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.project_app.models import Project

pytestmark = pytest.mark.django_db

ROOT = "/section-owner/paper/security/"
PAGES = [
    "",
    "alerts/",
    "alerts/1/",
    "policy/",
    "advisories/",
    "dependabot/",
    "scans/",
    "api/dependencies/1/tree/",
]
ACTIONS = [
    "api/scan/",
    "api/alerts/1/dismiss/",
    "api/alerts/1/reopen/",
    "api/alerts/1/fix/",
]


@pytest.fixture
def folder(settings, tmp_path):
    """The folder of a public project with one file."""
    settings.BASE_DIR = tmp_path
    settings.ALLOWED_HOSTS = ["testserver"]
    owner = User.objects.create_user("section-owner", "o@example.org", "x")
    Project.objects.create(
        name="paper", slug="paper", owner=owner, visibility="public"
    )
    root = tmp_path / "data/users/section-owner/proj/paper"
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text("# Paper\n")
    return root


@pytest.fixture
def owner_client(folder):
    client = Client()
    client.force_login(User.objects.get(username="section-owner"))
    return client


@pytest.mark.parametrize("old_page", PAGES)
def test_an_old_page_is_a_404_for_the_owner(owner_client, old_page):
    # Arrange
    address = ROOT + old_page
    # Act
    response = owner_client.get(address)
    # Assert
    assert response.status_code == 404


@pytest.mark.parametrize("old_page", PAGES)
def test_an_old_page_is_a_404_for_a_visitor(folder, old_page):
    # Arrange
    address = ROOT + old_page
    # Act
    response = Client().get(address)
    # Assert
    assert response.status_code == 404


@pytest.mark.parametrize("action", ACTIONS)
def test_an_old_action_is_a_404_for_the_owner(owner_client, action):
    # Arrange
    address = ROOT + action
    # Act
    response = owner_client.post(address)
    # Assert
    assert response.status_code == 404


def test_a_folder_named_security_opens_as_a_folder(folder, owner_client):
    # Arrange
    (folder / "security").mkdir()
    (folder / "security" / "threat-model.md").write_text("notes\n")
    # Act
    response = owner_client.get(ROOT)
    # Assert
    assert "threat-model.md" in response.content.decode()
