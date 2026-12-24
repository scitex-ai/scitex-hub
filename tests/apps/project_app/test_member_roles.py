"""Another role for somebody who is in a project already, from the settings page."""

from __future__ import annotations

import shutil
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from apps.infra.accounts_app.models import UserProfile
from apps.infra.project_app.models import (
    GuestAccessEvent,
    GuestInvite,
    Project,
    ProjectMembership,
)
from apps.infra.project_app.services import guest_access, member_roles
from apps.infra.project_app.services.filesystem.paths import get_user_base_path

#: role: (level, may comment, may edit)
ROLES = {
    "viewer": ("read", False, False),
    "commenter": ("comment", True, False),
    "collaborator": ("write", True, True),
    "admin": ("admin", True, True),
}
GUEST_ROLES = ("viewer", "commenter", "collaborator")


class World:
    """A private project with a member, a managing member and a guest."""

    def __init__(self):
        tag = uuid.uuid4().hex[:8]
        self.people = {
            name: User.objects.create_user(f"{name}-{tag}")
            for name in ("owner", "member", "manager", "guest", "former", "stranger")
        }
        UserProfile.objects.filter(user=self.people["guest"]).update(
            account_type=UserProfile.ACCOUNT_GUEST
        )
        self.people["guest"] = User.objects.get(pk=self.people["guest"].pk)
        owner = self.people["owner"]
        self.project = Project.objects.create(
            name="p", slug="p", owner=owner, visibility="private"
        )
        self.rows = {
            "member": self._row("member", "viewer"),
            "manager": self._row("manager", "admin"),
            "former": self._row("former", "viewer", timezone.now()),
        }
        self.invite, _raw = guest_access.create_invite(self.project, owner)
        self.rows["guest"] = guest_access.accept_invite(
            self.invite, self.people["guest"]
        )

    def _row(self, name, role, until=None):
        return ProjectMembership.objects.create(
            project=self.project,
            user=self.people[name],
            role=role,
            permission_level=ProjectMembership.LEVEL_OF_ROLE[role],
            expires_at=until and until - timedelta(minutes=1),
        )

    def held(self, name) -> tuple:
        row = ProjectMembership.objects.get(pk=self.rows[name].pk)
        return row.role, row.permission_level

    @property
    def settings(self) -> str:
        return f"/{self.project.owner.username}/{self.project.slug}/settings/"

    def client(self, name, language="en") -> Client:
        client = Client(HTTP_ACCEPT_LANGUAGE=language)
        if name != "visitor":
            client.force_login(self.people[name])
        client.cookies["django_language"] = language
        return client

    def give(self, name, role, by="owner", language="en"):
        """*by* gives the person *name* the *role*, as the page does."""
        return self.client(by, language).post(
            f"{self.settings}members/role/",
            {"member": self.rows[name].pk, "role": role},
        )


@pytest.fixture
def world(db):
    world = World()
    yield world
    shutil.rmtree(get_user_base_path(world.people["owner"]).parent, ignore_errors=True)


@pytest.mark.parametrize("role", ROLES)
def test_the_owner_gives_a_member_each_role(world, role):
    # Arrange
    level, _comments, _edits = ROLES[role]
    # Act
    answer = world.give("member", role)
    # Assert
    assert (answer.status_code, world.held("member")) == (200, (role, level))


@pytest.mark.parametrize("role", ROLES)
def test_the_new_role_counts_at_once(world, role):
    # Arrange
    member, project = world.people["member"], world.project
    # Act
    world.give("member", role)
    # Assert
    assert (project.can_comment(member), project.can_edit(member)) == ROLES[role][1:]


def test_a_role_is_also_taken_back(world):
    # Arrange
    world.give("member", "collaborator")
    # Act
    world.give("member", "viewer")
    # Assert
    assert world.held("member") == ("viewer", "read")


@pytest.mark.parametrize("role", GUEST_ROLES)
def test_a_guest_gets_each_role_of_a_guest(world, role):
    # Arrange
    level = ROLES[role][0]
    # Act
    world.give("guest", role)
    # Assert
    assert world.held("guest") == (role, level)


def test_the_end_date_of_a_guest_stays(world):
    # Arrange
    before = world.rows["guest"].expires_at
    # Act
    world.give("guest", "collaborator")
    # Assert
    assert ProjectMembership.objects.get(pk=world.rows["guest"].pk).expires_at == before


def test_the_invite_of_a_guest_names_the_new_role(world):
    # Arrange
    world.give("guest", "collaborator")
    # Act
    invite = GuestInvite.objects.get(pk=world.invite.pk)
    # Assert
    assert invite.role == GuestInvite.ROLE_EDITOR


def test_the_change_of_a_guest_is_recorded(world):
    # Arrange
    world.give("guest", "commenter")
    # Act
    event = GuestAccessEvent.objects.get(action="role_changed")
    # Assert
    assert (event.user, event.detail["role"]) == (world.people["owner"], "commenter")


def test_a_guest_never_gets_to_manage(world):
    # Arrange
    before = world.held("guest")
    # Act
    answer = world.give("guest", "admin")
    # Assert
    assert (answer.status_code, world.held("guest")) == (403, before)


@pytest.mark.parametrize("role", ["", "owner", "editor", "read", "root"])
def test_a_role_that_does_not_exist_is_refused(world, role):
    # Arrange
    before = world.held("member")
    # Act
    answer = world.give("member", role)
    # Assert
    assert (answer.status_code, world.held("member")) == (400, before)


@pytest.mark.parametrize("by", ["manager", "member", "guest"])
@pytest.mark.parametrize("whose", ["member", "manager", "guest"])
def test_nobody_in_the_project_but_the_owner_changes_a_role(world, by, whose):
    # Arrange
    before = world.held(whose)
    # Act
    answer = world.give(whose, "collaborator", by=by)
    # Assert
    assert (answer.status_code, world.held(whose)) == (403, before)


@pytest.mark.parametrize("by, status", [("stranger", 404), ("visitor", 302)])
def test_who_is_not_in_the_project_changes_nothing(world, by, status):
    # Arrange
    before = world.held("member")
    # Act
    answer = world.give("member", "admin", by=by)
    # Assert
    assert (answer.status_code, world.held("member")) == (status, before)


def test_the_role_of_the_owner_is_not_changed(world):
    # Arrange
    world.rows["owner"] = ProjectMembership.objects.create(
        project=world.project,
        user=world.people["owner"],
        role="owner",
        permission_level="admin",
    )
    # Act
    answer = world.give("owner", "viewer")
    # Assert
    assert (answer.status_code, world.held("owner")) == (403, ("owner", "admin"))


def test_a_member_of_another_project_is_not_found(world):
    # Arrange
    other = Project.objects.create(
        name="q", slug="q", owner=world.people["stranger"], visibility="private"
    )
    ProjectMembership.objects.filter(pk=world.rows["member"].pk).update(project=other)
    # Act
    answer = world.give("member", "admin")
    # Assert
    assert (answer.status_code, world.held("member")) == (404, ("viewer", "read"))


@pytest.mark.parametrize("member", ["", "x", "0", "-1"])
def test_somebody_who_is_not_there_is_not_found(world, member):
    # Arrange
    data = {"member": member, "role": "viewer"}
    # Act
    answer = world.client("owner").post(f"{world.settings}members/role/", data)
    # Assert
    assert answer.status_code == 404


def test_access_that_ended_does_not_come_back(world):
    # Arrange
    former = world.people["former"]
    # Act
    answer = world.give("former", "collaborator")
    # Assert
    assert (answer.status_code, world.project.can_view(former)) == (404, False)


def test_a_link_changes_no_role(world):
    # Arrange
    query = {"member": world.rows["member"].pk, "role": "admin"}
    # Act
    answer = world.client("owner").get(f"{world.settings}members/role/", query)
    # Assert
    assert (answer.status_code, world.held("member")) == (405, ("viewer", "read"))


@pytest.mark.parametrize(
    "language, words",
    [("ja", "の役割は「コメント」です。"), ("en", "now has the role: Comment.")],
)
def test_the_answer_says_that_it_is_saved(world, language, words):
    # Arrange
    name = "member"
    # Act
    answer = world.give(name, "commenter", language=language).json()
    # Assert
    assert answer["message"].endswith(words)


@pytest.mark.parametrize(
    "language, words",
    [
        ("ja", "ゲストはプロジェクトを管理できません。"),
        ("en", "A guest cannot manage a project."),
    ],
)
def test_the_answer_says_why_it_is_refused(world, language, words):
    # Arrange
    name = "guest"
    # Act
    answer = world.give(name, "admin", language=language).json()
    # Assert
    assert answer["message"] == words


def _menu(page: str, member) -> str:
    """The role menu of *member* on the settings page."""
    return page.split(f'data-member-role="{member.pk}"')[1].split("</select>")[0]


@pytest.mark.parametrize("name, role", [("member", "commenter"), ("guest", "viewer")])
def test_the_page_shows_the_role_that_is_saved(world, name, role):
    # Arrange
    world.give(name, role)
    # Act
    page = world.client("owner").get(world.settings).content.decode()
    # Assert
    assert f'value="{role}" selected' in _menu(page, world.rows[name])


@pytest.mark.parametrize("name, offered", [("member", True), ("guest", False)])
def test_managing_is_not_offered_for_a_guest(world, name, offered):
    # Arrange
    client = world.client("owner")
    # Act
    menu = _menu(client.get(world.settings).content.decode(), world.rows[name])
    # Assert
    assert ('value="admin"' in menu) is offered


def test_nobody_has_two_menus(world):
    # Arrange
    client = world.client("owner")
    # Act
    page = client.get(world.settings).content.decode()
    # Assert
    assert {page.count(f'data-member-role="{r.pk}"') for r in world.rows.values()} == {
        0,  # access that ended
        1,
    }


@pytest.mark.parametrize("language", ["ja", "en"])
def test_the_page_says_what_each_role_may_do(world, language):
    # Arrange
    client = world.client("owner", language)
    # Act
    page = client.get(world.settings).content.decode()
    # Assert
    from django.utils import translation
    from django.utils.html import escape

    with translation.override(language):
        words = [escape(role["does"]) for role in member_roles.MEMBER_ROLES]
        assert all(f"<dd>{does}</dd>" in page for does in words)


def test_an_unknown_role_invites_nobody(world):
    # Arrange
    data = {
        "action": "add_collaborator",
        "collaborator_username": world.people["stranger"].username,
        "collaborator_role": "root",
    }
    # Act
    world.client("owner").post(world.settings, data)
    # Assert
    assert not world.project.invitations.exists()


@pytest.mark.parametrize("name", ["member", "guest"])
@pytest.mark.parametrize("role", GUEST_ROLES)
def test_only_who_may_edit_writes_files_by_pasting(world, name, role):
    # Arrange
    from django.core.files.uploadedfile import SimpleUploadedFile

    world.give(name, role)
    data = {
        "project_id": world.project.pk,
        "files": SimpleUploadedFile("a.txt", b"a"),
    }
    # Act
    answer = world.client(name).post("/apps/console/api/paste-upload/", data)
    # Assert
    assert (answer.status_code == 200) is (name == "member" and ROLES[role][2])
