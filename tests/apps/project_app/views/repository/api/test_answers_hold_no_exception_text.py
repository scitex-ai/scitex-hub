"""When something breaks, the answer is a sentence and not the exception's text.

The disk really refuses (a read-only folder), and the exception names the path.
"""

import json
import zipfile

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings

from apps.infra.project_app.models import Project

pytestmark = [pytest.mark.django_db, pytest.mark.security]

API = "/plain/lab/api/files"


@pytest.fixture
def client(tmp_path):
    owner = User.objects.create_user("plain", "plain@example.org", password="x")
    with override_settings(BASE_DIR=tmp_path):
        project = Project.objects.create(name="lab", slug="lab", owner=owner)
        root = project.get_local_path()
        root.mkdir(parents=True, exist_ok=True)
        (root / "a.txt").write_text("a")
        with zipfile.ZipFile(root / "b.figz", "w") as bundle:
            bundle.writestr("x", "x")
        locked = root / "locked"
        locked.mkdir()
        (locked / "in.txt").write_text("in")
        locked.chmod(0o555)
        client = Client()
        client.force_login(owner)
        yield client
        locked.chmod(0o755)


@pytest.mark.parametrize(
    ("action", "body"),
    [
        ("create", {"path": "locked/new.txt"}),
        ("rename", {"old_path": "locked/in.txt", "new_name": "x.txt"}),
        ("move", {"source_path": "a.txt", "dest_path": "locked/a.txt"}),
        ("copy", {"source_path": "a.txt", "dest_path": "locked/a.txt"}),
        ("delete", {"path": "locked/in.txt"}),
        ("symlink", {"source": "a.txt", "target": "locked/link"}),
        ("extract-bundle", {"bundle_path": "b.figz", "output_path": "locked/out"}),
    ],
)
def test_a_refusal_of_the_disk_does_not_name_the_servers_path(client, action, body):
    # Arrange
    expected = "This did not work. Please try again, and tell us if it happens again."
    # Act
    answer = client.post(
        f"{API}/{action}/", json.dumps(body), content_type="application/json"
    )
    # Assert
    assert (answer.status_code, answer.json()["error"]) == (500, expected)


def test_an_address_inside_our_network_is_refused_in_plain_words(client):
    # Arrange
    body = {"url": "http://127.0.0.1:3000/secret"}
    # Act
    answer = client.post(
        f"{API}/upload-url/", json.dumps(body), content_type="application/json"
    )
    # Assert
    assert (answer.status_code, answer.json()["error"]) == (
        400,
        "This address cannot be used. Give a public http or https address.",
    )


@pytest.mark.parametrize(
    "body",
    [
        {"bundle_path": "../other/b.figz", "output_path": "out"},
        {"bundle_path": "b.figz", "output_path": "../other/out"},
        {"bundle_path": "b.figz", "output_path": "."},
    ],
)
def test_a_bundle_stays_in_the_project(client, body):
    # Arrange
    url = f"{API}/extract-bundle/"
    # Act
    answer = client.post(url, json.dumps(body), content_type="application/json")
    # Assert
    assert (answer.status_code, answer.json()["error"]) == (
        400,
        "This path cannot be used in this project.",
    )
