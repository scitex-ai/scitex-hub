"""The SSH key page tells what happened in plain words; server errors go to the log.

No Git server runs in the tests, so registering a key there really fails.
"""

import subprocess

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from apps.infra.accounts_app.models import WorkspaceSSHKey
from apps.infra.gitea_app.models import GitAccount

pytestmark = pytest.mark.django_db


@pytest.fixture
def person(client, django_user_model):
    user = django_user_model.objects.create_user("ssh-notice", password=None)
    client.force_login(user)
    return user


@pytest.fixture
def public_key(tmp_path):
    subprocess.run(
        [
            "ssh-keygen",
            "-q",
            "-t",
            "ed25519",
            "-N",
            "",
            "-C",
            "t",
            "-f",
            tmp_path / "k",
        ],
        check=True,
    )
    return (tmp_path / "k.pub").read_text().strip()


@pytest.fixture
def no_git_server(settings, tmp_path):
    settings.BASE_DIR = tmp_path  # where the Hub keeps the keys it makes
    settings.SCITEX_HUB_GITEA_URL = "http://127.0.0.1:9"
    settings.GITEA_API_URL = "http://127.0.0.1:9/api/v1"


def notices(client, data, language="en"):
    client.cookies["django_language"] = language
    answer = client.post(reverse("accounts_app:ssh_keys"), data)
    return [str(message) for message in get_messages(answer.wsgi_request)]


def test_a_workspace_key_the_git_server_did_not_take(
    client, person, public_key, no_git_server
):
    data = {
        "action": "add_workspace_key",
        "title": "Laptop",
        "public_key": public_key,
        "sync_to_gitea": "on",
    }
    told = " ".join(notices(client, data))
    assert "the Git server did not take it" in told
    assert not [w for w in ("127.0.0.1", "Error", "http", "/home") if w in told]
    assert WorkspaceSSHKey.objects.filter(user=person, title="Laptop").exists()


def test_the_same_in_japanese(client, person, public_key, no_git_server):
    data = {
        "action": "add_workspace_key",
        "title": "Laptop",
        "public_key": public_key,
        "sync_to_gitea": "on",
    }
    assert "Git サーバーには登録できませんでした" in " ".join(
        notices(client, data, "ja")
    )


def test_a_key_that_may_still_work_on_the_git_server(client, person, no_git_server):
    GitAccount.objects.create(user=person, account_id=1)
    notices(client, {"action": "generate"})
    told = " ".join(notices(client, {"action": "delete"}))
    assert "it may still open your repositories there" in told
    assert not [w for w in ("127.0.0.1", "Error", "http", "/home") if w in told]


def test_no_address_of_the_server_itself_is_named():
    from apps.infra.accounts_app.views import ssh_views

    with open(ssh_views.__file__, encoding="utf-8") as source:
        assert "127.0.0.1" not in source.read()


def test_a_workspace_key_that_may_still_work_on_the_git_server(
    client, person, public_key, no_git_server
):
    GitAccount.objects.create(user=person, account_id=1)
    notices(
        client,
        {"action": "add_workspace_key", "title": "Laptop", "public_key": public_key},
    )
    key = WorkspaceSSHKey.objects.get(user=person)
    told = " ".join(
        notices(client, {"action": "delete_workspace_key", "key_id": key.pk})
    )
    assert "it may still open your repositories there" in told
    assert not WorkspaceSSHKey.objects.filter(pk=key.pk).exists()
