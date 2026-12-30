"""The role between viewing and editing: read, comment, edit, for everybody.

Requests go through the whole site (middleware, the gate for guests, the view),
and what is checked is whether the words were written.
"""

from __future__ import annotations

import json
import shutil
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, RequestFactory
from django.utils import timezone

from apps.infra.accounts_app.models import UserProfile
from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import (
    GuestInvite,
    Issue,
    IssueComment,
    Project,
    ProjectInvitation,
    ProjectMembership,
    PullRequest,
    PullRequestComment,
    PullRequestReview,
)
from apps.infra.project_app.services import guest_access
from apps.infra.project_app.services import review_tickets as rt
from apps.infra.project_app.services.filesystem.paths import get_user_base_path
from apps.infra.project_app.services.project_scope import HubProjectStorage
from apps.workspace.writer_app.models import Manuscript
from apps.workspace.writer_app.views.collaboration import comments

#: name: (permission level, guest account?). "former" had it until a minute ago.
MEMBERS = {
    "manager": ("admin", False),
    "editor": ("write", False),
    "commenter": ("comment", False),
    "viewer": ("read", False),
    "guest_editor": ("write", True),
    "guest_commenter": ("comment", True),
    "guest_viewer": ("read", True),
    "former": ("comment", False),
}
EVERYBODY = ("owner", *MEMBERS, "stranger", "visitor")
EDIT = {"owner", "manager", "editor", "guest_editor"}
COMMENT = EDIT | {"commenter", "guest_commenter"}
READ = COMMENT | {"viewer", "guest_viewer"}
#: The role menu of the form that invites a member.
INVITED = "collaborator_role"
#: Guest accounts reach neither pull requests nor the Live Paper app.
GUESTS = {"guest_editor", "guest_commenter", "guest_viewer"}


class World:
    """A private project with an issue, a pull request, a review and a paper."""

    def __init__(self):
        self.tag = uuid.uuid4().hex[:8]
        self.people = {
            name: User.objects.create_user(f"{name}-{self.tag}")
            for name in EVERYBODY
            if name != "visitor"
        }
        owner = self.people["owner"]
        self.folder = get_user_base_path(owner) / "p"
        paper = self.folder / "data/live_paper/bundle"
        paper.mkdir(parents=True)
        (paper / "claims.json").write_text("[]")
        (paper / "manuscript.tex").write_text("\\documentclass{article}")
        self.paper_comments = paper / "live-paper-comments.json"
        self.project = Project.objects.create(
            name="p", slug="p", owner=owner, visibility="private"
        )
        for name, (level, guest) in MEMBERS.items():
            if guest:
                UserProfile.objects.filter(user=self.people[name]).update(
                    account_type=UserProfile.ACCOUNT_GUEST
                )
            # A fresh one: the signal cached the profile on the old one.
            self.people[name] = User.objects.get(pk=self.people[name].pk)
            ended = timezone.now() - timedelta(minutes=1)
            ProjectMembership.objects.create(
                project=self.project,
                user=self.people[name],
                permission_level=level,
                expires_at=ended if name == "former" else None,
            )
        self.issue = Issue.objects.create(
            project=self.project, title="t", description="d", author=owner
        )
        self.pull = PullRequest.objects.create(
            project=self.project, number=1, title="t", author=owner, source_branch="b"
        )
        rt.submit(self.project, owner)
        self.ticket = rt.open_ticket(
            self.project, rt.Poster(user=owner), title="t", body="b", kind="question"
        )
        self.people["visitor"] = AnonymousUser()

    @property
    def handle(self) -> str:
        return f"{self.project.owner.username}/p"

    def client(self, name) -> Client:
        client = Client()
        if name != "visitor":
            client.force_login(self.people[name])
        return client

    def written(self) -> int:
        """How many opinions there are, wherever they can be written."""
        rows = (Issue, IssueComment, PullRequestComment, PullRequestReview)
        paper = 0
        if self.paper_comments.is_file():
            paper = len(json.loads(self.paper_comments.read_text())["comments"])
        return sum(model.objects.count() for model in rows) + paper

    def who_writes(self, path, data, **how) -> set:
        """Everybody whose POST to *path* leaves one more opinion."""
        writers = set()
        for name in EVERYBODY:
            before = self.written()
            self.client(name).post(path, data, **how)
            if self.written() == before + 1:
                writers.add(name)
        return writers


@pytest.fixture
def world(db):
    world = World()
    yield world
    shutil.rmtree(world.folder.parent, ignore_errors=True)


def _names(world, allows) -> set:
    return {name for name in EVERYBODY if allows(world.people[name])}


@pytest.mark.parametrize(
    "right, expected",
    [("can_view", READ), ("can_comment", COMMENT), ("can_edit", EDIT)],
)
def test_who_has_which_right(world, right, expected):
    # Arrange
    allows = getattr(world.project, right)
    # Act
    names = _names(world, allows)
    # Assert
    assert names == expected


@pytest.mark.parametrize("place", ["issues/", "issues/1/", "review/", "review/3/"])
def test_who_may_look_reads_the_opinions(world, place):
    # Arrange
    path = f"/{world.handle}/{place}"
    # Act
    names = {
        name for name in EVERYBODY if world.client(name).get(path).status_code == 200
    }
    # Assert
    assert names == READ


@pytest.mark.parametrize(
    "place, data",
    [
        ("issues/new/", {"title": "mine"}),
        ("issues/1/comment/", {"content": "mine"}),
        ("issues/api/1/comment/", {"content": "mine"}),
        ("review/3/", {"body": "mine"}),
        (
            "review/",
            {"action": "open", "title": "mine", "body": "b", "type": "question"},
        ),
    ],
)
def test_who_writes_on_the_project_pages(world, place, data):
    # Arrange
    path = f"/{world.handle}/{place}"
    # Act
    names = world.who_writes(path, data)
    # Assert
    assert names == COMMENT


@pytest.mark.parametrize(
    "place, data",
    [
        ("pull/1/comment/", {"content": "mine"}),
        ("pull/1/review/", {"content": "mine", "state": "commented"}),
    ],
)
def test_who_writes_on_a_pull_request(world, place, data):
    # Arrange
    path = f"/{world.handle}/{place}"
    # Act
    names = world.who_writes(path, data)
    # Assert
    assert names == COMMENT - GUESTS


def test_who_writes_on_the_live_paper(world):
    # Arrange
    path = f"/apps/live-paper/api/comments?project={world.handle}"
    data = json.dumps({"comment": {"body": "mine", "target": {"page": 1}}})
    # Act
    names = world.who_writes(path, data, content_type="application/json")
    # Assert
    assert names == COMMENT - GUESTS


@pytest.mark.parametrize("name, status", [("commenter", 201), ("viewer", 403)])
def test_the_live_paper_api_asks_for_the_same_right(world, name, status):
    # Arrange
    _row, key = APIKey.create_key(world.people[name], "k", ["*"])
    body = {"project": world.handle, "body": "mine", "target": {"page": 1}}
    # Act
    answer = Client().post(
        "/api/v1/live-paper/comments",
        json.dumps(body),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {key}",
        HTTP_IDEMPOTENCY_KEY=uuid.uuid4().hex,
    )
    # Assert
    assert answer.status_code == status


@pytest.mark.parametrize("author, allowed", [("commenter", True), ("owner", False)])
def test_a_commenter_signs_with_their_own_name(world, author, allowed):
    # Arrange
    comment = {"body": "b", "author": world.people[author].username}
    request = RequestFactory().post(
        "/apps/live-paper/api/comments",
        json.dumps({"comment": comment}),
        content_type="application/json",
    )
    request.user = world.people["commenter"]
    # Act
    answer = HubProjectStorage().can_write(world.handle, request)
    # Assert
    assert answer is allowed


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/apps/live-paper/api/comments"),
        ("PUT", "/apps/live-paper/api/comments"),
        ("POST", "/apps/live-paper/api/event-log"),
        ("POST", "/apps/live-paper/api/comments/x"),
        ("POST", "/apps/writer/api/save"),
        ("POST", "/api/v1/hub/files"),
    ],
)
def test_the_apps_get_no_right_to_write_from_a_commenter(world, method, path):
    # Arrange
    request = RequestFactory().generic(method, path)
    request.user = world.people["commenter"]
    # Act
    answer = HubProjectStorage().can_write(world.handle, request)
    # Assert
    assert answer is False


@pytest.mark.parametrize(
    "route", ["api/file-create/", "api/git/commit/", "upload/", "new/"]
)
def test_a_commenting_guest_changes_no_files(world, route):
    # Arrange
    client = world.client("guest_commenter")
    # Act
    answer = client.post(f"/{world.handle}/{route}", {"path": "a.txt"})
    # Assert
    assert answer.status_code in (403, 404)


@pytest.mark.parametrize(
    "place, mark",
    [
        ("issues/", "/issues/new/"),
        ("issues/1/", "new-comment-form"),
        ("review/", 'name="action" value="open"'),
        ("review/3/", "rv-reply"),
        ("pull/1/", "commentForm"),
    ],
)
def test_the_pages_offer_writing_to_those_who_may(world, place, mark):
    # Arrange
    names = ("owner", "editor", "commenter", "viewer")
    # Act
    offered = {
        name
        for name in names
        if mark in world.client(name).get(f"/{world.handle}/{place}").content.decode()
    }
    # Assert
    assert offered == {"owner", "editor", "commenter"}


@pytest.mark.parametrize(
    "name, expected",
    [("stranger", True), ("viewer", True), ("former", True), ("visitor", False)],
)
def test_a_public_project_takes_opinions_from_everybody_signed_in(
    world, name, expected
):
    # Arrange
    Project.objects.filter(pk=world.project.pk).update(visibility="public")
    world.project.refresh_from_db()
    # Act
    allowed = world.project.can_comment(world.people[name])
    # Assert
    assert allowed is expected


@pytest.mark.parametrize(
    "view, method, expected",
    [("list_comments", "GET", READ), ("create_comment", "POST", COMMENT)],
)
def test_who_reads_and_writes_on_the_manuscript(world, view, method, expected):
    # Arrange
    paper, _new = Manuscript.objects.get_or_create(
        project=world.project, defaults={"owner": world.people["owner"]}
    )
    words = {"section_id": "s", "line_start": 1, "line_end": 1, "text": "mine"}

    def works(user) -> bool:
        request = RequestFactory().generic(method, "/", json.dumps(words))
        request.user = user
        return getattr(comments, view)(request, paper.pk).status_code in (200, 201)

    # Act
    names = _names(world, works)
    # Assert
    assert names == expected


def test_who_may_only_look_no_longer_rewrites_their_own_issue(world):
    # Arrange
    viewer = world.people["viewer"]
    issue = Issue.objects.create(project=world.project, title="t", author=viewer)
    # Act
    allowed = issue.can_edit(viewer)
    # Assert
    assert allowed is False


def test_the_owner_invites_a_member_to_comment(world):
    # Arrange
    data = {
        "action": "add_collaborator",
        "collaborator_username": world.people["stranger"].username,
        "collaborator_role": "commenter",
    }
    # Act
    world.client("owner").post(f"/{world.handle}/settings/", data)
    # Assert
    assert ProjectInvitation.objects.get().permission_level == "comment"


def test_the_owner_invites_a_guest_to_comment(world):
    # Arrange
    data = {"action": "invite", "role": "commenter", "access_days": "30"}
    # Act
    world.client("owner").post(f"/{world.handle}/settings/guests/", data)
    # Assert
    assert GuestInvite.objects.get().permission_level == "comment"


def test_an_accepted_guest_invite_lets_them_comment(world):
    # Arrange
    invite, _raw = guest_access.create_invite(
        world.project, world.people["owner"], role="commenter"
    )
    stranger = world.people["stranger"]
    # Act
    guest_access.accept_invite(invite, stranger)
    # Assert
    assert world.project.can_comment(stranger) and not world.project.can_edit(stranger)


@pytest.mark.parametrize("language, word", [("ja", "コメント"), ("en", "Comment")])
def test_the_settings_offer_the_role_to_members_and_guests(world, language, word):
    # Arrange
    client = world.client("owner")
    client.cookies["django_language"] = language
    # Act
    page = client.get(f"/{world.handle}/settings/").content.decode()
    # Assert
    forms = [page.split(f'<select name="{name}"')[1] for name in ("role", INVITED)]
    offer = f'<option value="commenter">{word}</option>'
    assert all(offer in form.split("</select>")[0] for form in forms)


# --- people invited before the role existed ----------------------------------

BEFORE = [("project_app", "0055_file_scan_since")]
AFTER = [("project_app", "0056_comment_level")]


def _people_of_before(apps):
    """One project with every kind of invitation; the ids of the rows."""
    get = lambda name: apps.get_model("project_app", name).objects  # noqa: E731
    users = apps.get_model("auth", "User").objects
    profiles = apps.get_model("accounts_app", "UserProfile").objects
    person = {
        name: users.create(username=f"mig-{name}")
        for name in ("owner", "reader", "guest", "editor", "asked")
    }
    profiles.create(user=person["guest"], account_type="guest")
    project = get("Project").create(name="mig", slug="mig", owner=person["owner"])
    for name, level, role in (
        ("reader", "read", "viewer"),
        ("guest", "read", "viewer"),
        ("editor", "write", "collaborator"),
    ):
        get("ProjectMembership").create(
            project=project, user=person[name], permission_level=level, role=role
        )
    get("ProjectInvitation").create(
        project=project,
        invited_user=person["asked"],
        invited_by=person["owner"],
        permission_level="read",
        role="viewer",
        token="mig-asked",
        expires_at=timezone.now() + timedelta(days=1),
    )
    for name in ("reader", "guest"):
        get("GuestInvite").create(
            project=project,
            invited_by=person["owner"],
            accepted_by=person[name],
            status="accepted",
            token_hash=f"mig-{name}",
            link_expires_at=timezone.now(),
        )


def _levels(apps) -> dict:
    """What everybody holds, as (permission level or invite role, role)."""
    get = lambda name: apps.get_model("project_app", name).objects  # noqa: E731
    members = get("ProjectMembership").filter(project__slug="mig")
    asked = get("ProjectInvitation").get(token="mig-asked")
    return {
        **{
            m.user.username.removeprefix("mig-"): (m.permission_level, m.role)
            for m in members.select_related("user")
        },
        "asked": (asked.permission_level, asked.role),
        "invites": sorted(
            get("GuestInvite")
            .filter(project__slug="mig")
            .values_list("token_hash", "role")
        ),
    }


def _migrate(to):
    executor = MigrationExecutor(connection)
    executor.migrate(to)
    return MigrationExecutor(connection).loader.project_state(to).apps


@pytest.fixture
def migrated(transactional_db):
    """What people hold before, after, and after going back."""
    accounts = MigrationExecutor(connection).loader.graph.leaf_nodes("accounts_app")
    try:
        _people_of_before(_migrate(BEFORE + accounts))
        yield {
            "before": _levels(_migrate(BEFORE + accounts)),
            "after": _levels(_migrate(AFTER + accounts)),
            "back": _levels(_migrate(BEFORE + accounts)),
        }
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())


def test_who_could_comment_before_still_can(migrated):
    # Arrange
    expected = {
        "reader": ("comment", "commenter"),
        "guest": ("read", "viewer"),
        "editor": ("write", "collaborator"),
        "asked": ("comment", "commenter"),
        "invites": [("mig-guest", "viewer"), ("mig-reader", "commenter")],
    }
    # Act
    after = migrated["after"]
    # Assert
    assert after == expected


def test_the_migration_goes_back(migrated):
    # Arrange
    before = migrated["before"]
    # Act
    back = migrated["back"]
    # Assert
    assert back == before


@pytest.mark.django_db
def test_the_migrations_say_what_the_models_say(capsys):
    # Arrange
    command = ("makemigrations", "project_app")
    # Act
    call_command(*command, dry_run=True)
    # Assert
    assert "No changes detected" in capsys.readouterr().out
