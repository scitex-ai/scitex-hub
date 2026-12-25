"""An account of the Git server is a person's own only when the Hub made it for them.

Everything the Hub does there in a person's name is tried under a name that was
somebody else's before, and must reach nothing of the old account.
"""

import contextlib
import json

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.accounts_app.models import UserProfile
from apps.infra.accounts_app.services.account_deletion import delete_user_account
from apps.infra.auth_app.adapters import SciTexSocialAccountAdapter
from apps.infra.gitea_app.exceptions import GiteaAPIError
from apps.infra.gitea_app.models import GitAccount
from apps.infra.gitea_app.services import org_sync
from apps.infra.gitea_app.services.gitea_sync_service import (
    ensure_gitea_user_exists,
    sync_ssh_key_to_gitea,
)
from apps.infra.organizations_app.models import Organization, OrganizationMembership
from apps.infra.project_app.models import Project
from apps.infra.project_app.services import project_git
from apps.infra.project_app.services.git_words import git_words
from apps.infra.project_app.services.repository_health_service import (
    NOT_YOURS,
    RepositoryHealthChecker,
)
from apps.workspace.apps_app.views.api_dev import _can_access_repo
from tests._git_server import GitServer

pytestmark = pytest.mark.django_db

KEY = (
    "ssh-ed25519 "
    "AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f me"
)


@pytest.fixture
def server(settings, tmp_path):
    settings.BASE_DIR = tmp_path
    with GitServer() as running:
        settings.GITEA_URL = running.url
        settings.GITEA_TOKEN = "t"  # pragma: allowlist secret
        yield running


@pytest.fixture
def old(server):
    """An account from before the Hub, with a private repository."""
    server.account("orchid", "old@example.org")
    server.repository("orchid", "letters")
    return server


def _newcomer(name="orchid"):
    user = User.objects.create_user(name, f"new-{name}@example.org")
    UserProfile.objects.update_or_create(
        user=user, defaults={"ssh_public_key": KEY, "ssh_key_fingerprint": ""}
    )
    return User.objects.get(pk=user.pk)


def _holds(server):
    return sorted(server.accounts), sorted(server.repositories), server.keys


def _asked_for_name(name):
    return (
        Client()
        .post(
            "/auth/api/check-username/",
            json.dumps({"username": name}),
            content_type="application/json",
        )
        .json()
    )


# ── the way in ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["orchid", "Orchid"])
def test_a_name_of_the_git_server_cannot_be_signed_up(old, name):
    # Arrange
    form = {
        "username": name,
        "email": "new@scitex.ai",
        "password": "Horse-Battery-51!",
        "agree_terms": "on",
    }
    # Act
    Client().post("/auth/signup/", form)
    # Assert
    assert not User.objects.filter(username__iexact="orchid").exists()


def test_the_form_says_the_name_is_taken_as_for_any_person(old):
    # Arrange
    User.objects.create_user("known-person")
    # Act
    said = [_asked_for_name(name) for name in ("orchid", "known-person")]
    # Assert
    assert (said[0] == said[1], said[0]["available"]) == (True, False)


@pytest.mark.parametrize("name", ["orchid", "administrator", "settings"])
def test_a_name_from_an_address_avoids_taken_and_reserved_ones(old, name):
    # Arrange
    made_from = SciTexSocialAccountAdapter()._generate_unique_username
    # Act
    made = made_from(User(), {"email": f"{name}@example.org"}, "google")
    # Assert
    assert made == f"{name}_1"


def test_a_name_can_be_chosen_while_the_git_server_is_away(server):
    # Arrange
    server.trouble.append(["GET", "/users/", "silent", 9])
    # Act
    said = _asked_for_name("orchid")
    # Assert
    assert said["available"] is True


# ── a person who has the name all the same ─────────────────────────────


@pytest.mark.parametrize("admin", [False, True])
def test_an_account_that_was_there_is_not_taken_over(old, admin):
    # Arrange
    old.accounts["orchid"]["is_admin"] = admin
    user = _newcomer()
    # Act
    with contextlib.suppress(GiteaAPIError):
        ensure_gitea_user_exists(user)
    # Assert
    assert (GitAccount.objects.count(), old.changes) == (0, [])


def test_no_key_of_the_person_reaches_it(old):
    # Arrange
    user = _newcomer()
    # Act
    done, _why = sync_ssh_key_to_gitea(user)
    # Assert
    assert (done, old.keys) == (False, {})


def test_the_key_page_does_not_put_one_there_either(old):
    # Arrange
    client = Client()
    client.force_login(_newcomer())
    form = {
        "action": "add_workspace_key",
        "title": "mine",
        "public_key": KEY,
        "sync_to_gitea": "on",
    }
    # Act
    client.post("/accounts/settings/ssh-keys/", form)
    # Assert
    assert old.keys == {}


def test_deleting_the_persons_account_leaves_it_alone(old):
    # Arrange
    user = _newcomer()
    before = _holds(old)
    # Act
    delete_user_account(user, requested_by=user)
    # Assert
    assert (_holds(old), old.changes) == (before, [])


def test_its_repositories_are_not_listed(old):
    # Arrange
    client = Client()
    client.force_login(_newcomer())
    # Act
    said = client.get("/orchid/api/repository-health/")
    # Assert
    assert (said.status_code, "letters" in said.content.decode()) == (200, False)


@pytest.mark.parametrize("act", ["sync", "restore", "delete"])
def test_nothing_of_it_can_be_synced_restored_or_deleted(old, act):
    # Arrange
    checker = RepositoryHealthChecker(_newcomer())
    acts = {
        "sync": lambda: checker.sync_repository("letters"),
        "restore": lambda: checker.restore_orphaned_repository("letters", "letters"),
        "delete": lambda: checker.delete_orphaned_repository("letters"),
    }
    # Act
    done = acts[act]()[0]
    # Assert
    assert (done, old.changes) == (False, [])


def test_sync_says_that_the_account_is_not_theirs_and_not_that_the_server_is_away(old):
    # Arrange
    user = _newcomer()
    Project.objects.bulk_create([Project(name="study", slug="study", owner=user)])
    # Act
    _done, words = RepositoryHealthChecker(user).sync_repository("study")
    # Assert
    assert words == str(NOT_YOURS)


def test_nothing_is_sent_to_its_repositories(old):
    # Arrange
    user = _newcomer()
    (project,) = Project.objects.bulk_create(
        [Project(name="letters", slug="letters", owner=user)]
    )
    # Act
    # Assert
    with pytest.raises(project_git.RepositoryRefused, match="no recorded"):
        project_git.address_of(project)


def test_a_push_says_why_nothing_was_sent():
    # Arrange
    refused = project_git.RepositoryRefused("account", "no recorded account")
    # Act
    said = git_words(refused.stderr())
    # Assert
    assert said.startswith("The owner of this project has no recorded account")


def test_its_private_repository_cannot_be_installed_as_an_app(old):
    # Arrange
    user = _newcomer()
    # Act
    may = _can_access_repo(user, "orchid", "letters")
    # Assert
    assert may is False


def test_its_memberships_do_not_become_the_persons(old):
    # Arrange
    user = _newcomer()
    Organization.objects.create(name="Lab", slug="lab")
    old.members["lab"] = ["orchid"]
    # Act
    org_sync.sync_org_member_added("lab", "orchid")
    org_sync.full_sync_org_members("lab")
    # Assert
    assert not OrganizationMembership.objects.filter(user=user).exists()


# ── a person whose account the Hub made ────────────────────────────────


@pytest.fixture
def own(server):
    user = _newcomer("violet")
    ensure_gitea_user_exists(user)
    return user


def test_the_account_the_hub_makes_is_recorded(server, own):
    # Arrange
    made = server.accounts["violet"]["id"]
    # Act
    recorded = GitAccount.objects.get(user=own).account_id
    # Assert
    assert recorded == made


def test_one_made_after_the_hub_gave_up_waiting_is_recorded_too(server):
    # Arrange
    server.slow_to_make = True
    user = _newcomer("violet")
    # Act
    ensure_gitea_user_exists(user)
    # Assert
    recorded = GitAccount.objects.get(user=user).account_id
    assert recorded == server.accounts["violet"]["id"]


def test_the_persons_key_goes_to_the_own_account(server, own):
    # Arrange
    # Act
    done, _why = sync_ssh_key_to_gitea(own)
    # Assert
    assert (done, [k["key"] for k in server.keys["violet"]]) == (True, [KEY])


def test_a_project_of_the_person_has_an_address(server, own):
    # Arrange
    (project,) = Project.objects.bulk_create(
        [Project(name="study", slug="study", owner=own)]
    )
    # Act
    address = project_git.address_of(project)
    # Assert
    assert address == f"{server.url}/violet/study.git"


def test_deleting_the_person_removes_the_own_account(server, own):
    # Arrange
    server.repository("violet", "study")
    # Act
    delete_user_account(own, requested_by=own)
    # Assert
    assert _holds(server)[:2] == ([], [])


@pytest.mark.parametrize("change", ["another account", "an administrator"])
def test_a_recorded_account_that_changed_is_left_alone(server, own, change):
    # Arrange
    if change == "another account":
        server.account("violet", "other@example.org")
    else:
        server.accounts["violet"]["is_admin"] = True
    server.repository("violet", "study")
    before = _holds(server)
    # Act
    done, _why = sync_ssh_key_to_gitea(own)
    delete_user_account(own, requested_by=own)
    # Assert
    assert (done, _holds(server)) == (False, before)


# EOF
