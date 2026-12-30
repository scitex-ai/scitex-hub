"""Who manages a project: every address and act of the settings, for everybody."""

from __future__ import annotations

import json
import shutil

import pytest
from django.core import mail
from django.test import RequestFactory

from apps.infra.project_app.models import GuestAccessEvent, Project, ProjectMembership
from apps.infra.project_app.services import act_mail
from apps.infra.project_app.services.filesystem.paths import get_user_base_path
from apps.workspace.console_app.models import ProjectService
from apps.workspace.console_app.services.jupyter_lab._isolation import ISOLATION_MARKER
from apps.workspace.console_app.workspace_api import execution
from tests.apps.project_app._managed_project import (
    EVERYBODY,
    MANAGERS,
    World,
    member_data,
)


@pytest.fixture
def world(db, settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    world = World()
    yield world
    shutil.rmtree(get_user_base_path(world.people["owner"]).parent, ignore_errors=True)


def _name(world, person="newcomer") -> str:
    return world.people[person].username


def _whole(world) -> str:
    return f"{_name(world, 'owner')}/p"


#: What the pages send for each act: (page, data).
ACTS = {
    "invite a member": lambda w: (
        "settings/",
        {
            "action": "add_collaborator",
            "collaborator_username": _name(w),
            "collaborator_role": "admin",
        },
    ),
    "cancel an invitation": lambda w: (
        "settings/",
        {"cancel_invitation": w.invitation.pk},
    ),
    "raise a role": lambda w: (
        "settings/members/role/",
        member_data(w, "viewer", role="collaborator"),
    ),
    "make somebody manage": lambda w: (
        "settings/members/role/",
        member_data(w, "editor", role="admin"),
    ),
    "remove a member": lambda w: ("settings/members/remove/", member_data(w, "viewer")),
    "remove a guest": lambda w: (
        "settings/members/remove/",
        member_data(w, "guest_viewer"),
    ),
    "invite a guest": lambda w: (
        "settings/guests/",
        {"action": "invite", "role": "editor"},
    ),
    "cancel a guest's invite": lambda w: (
        "settings/guests/",
        {"action": "revoke", "invite_id": w.invite.pk, "expected_status": "pending"},
    ),
    "publish": lambda w: (
        "settings/",
        {"action": "update_visibility", "visibility": "public"},
    ),
    "describe": lambda w: (
        "settings/",
        {"action": "update_general", "name": "p", "description": "new"},
    ),
    "answer a key": lambda w: ("settings/keys/", {"finding": w.finding.pk}),
    "delete in the settings": lambda w: (
        "settings/",
        {"action": "delete_repository", "confirmation": _whole(w)},
    ),
    "delete on its page": lambda w: ("delete/", {"confirmation": _whole(w)}),
}


def test_who_manages_the_project(world):
    # Arrange
    project = world.project
    # Act
    names = {name for name in EVERYBODY if project.can_manage(world.people[name])}
    # Assert
    assert names == MANAGERS


@pytest.mark.parametrize("what", ACTS)
def test_who_does_each_act(world, what):
    # Arrange
    act = ACTS[what]
    # Act
    names = world.who_changes(lambda w, name: w.post(name, *act(w)))
    # Assert
    assert names == MANAGERS


@pytest.mark.parametrize(
    "method, data",
    [
        ("PATCH", lambda w: {"visibility": "public"}),
        ("DELETE", lambda w: {"confirm": _whole(w)}),
    ],
)
def test_the_web_api_asks_the_same(world, method, data):
    # Arrange
    sent = data(world)
    # Act
    names = world.who_changes(lambda w, name: w.call(name, method, sent))
    # Assert
    assert names == MANAGERS


@pytest.mark.parametrize("address", ["settings/", "settings/keys/", "delete/"])
def test_who_opens_the_settings(world, address):
    # Arrange
    path = world.base + address
    # Act
    names = {n for n in EVERYBODY if world.client(n).get(path).status_code == 200}
    # Assert
    assert names == MANAGERS


@pytest.mark.parametrize("address", ["copy/", "edit/"])
def test_what_stays_with_the_owner(world, address):
    # Arrange
    path = world.base + address
    # Act
    names = {n for n in EVERYBODY if world.client(n).get(path).status_code == 200}
    # Assert
    assert names == {"owner"}


def test_only_the_owner_renames(world):
    # Arrange
    data = {"action": "update_general", "name": "q", "rename_confirmed": "1"}
    # Act
    world.post("manager", "settings/", data)
    # Assert
    assert world.project.name == "p"


@pytest.mark.parametrize("act", ["members/role/", "members/remove/"])
@pytest.mark.parametrize("whose", ["manager", "other_manager"])
def test_who_manages_is_changed_by_the_owner_or_themselves(world, act, whose):
    # Arrange
    data = member_data(world, whose, role="viewer")
    # Act
    names = world.who_changes(lambda w, name: w.post(name, f"settings/{act}", data))
    # Assert
    assert names == {"owner", whose}


@pytest.mark.parametrize("what", ACTS)
def test_an_open_page_does_nothing_after_the_role_was_lowered(world, what):
    # Arrange
    client = world.client("manager")
    opened = client.get(world.base + "settings/").status_code
    data = member_data(world, "manager", role="collaborator")
    world.post("owner", "settings/members/role/", data)
    before = world.state()
    page, sent = ACTS[what](world)
    # Act
    answer = client.post(world.base + page, sent)
    # Assert
    refused = (
        answer.status_code in (403, 404) or answer.headers["Location"] == world.base
    )
    assert (opened, refused, world.state()) == (200, True, before)


@pytest.mark.parametrize("act", ["members/role/", "members/remove/"])
def test_nobody_changes_the_owner(world, act):
    # Arrange
    owner = world.people["owner"]
    row = ProjectMembership.objects.create(
        project=world.project, user=owner, role="owner", permission_level="admin"
    )
    data = {"member": row.pk, "role": "viewer"}
    # Act
    names = world.who_changes(lambda w, name: w.post(name, f"settings/{act}", data))
    # Assert
    assert names == set()


@pytest.mark.parametrize(
    "whose, role, status",
    [
        ("guest_editor", "admin", 403),
        ("admin_until", "admin", 403),
        ("editor", "owner", 400),
    ],
)
def test_who_manages_gives_no_such_role(world, whose, role, status):
    # Arrange
    before = world.state()
    data = member_data(world, whose, role=role)
    # Act
    answer = world.post("manager", "settings/members/role/", data)
    # Assert
    assert (answer.status_code, world.state()) == (status, before)


def test_who_was_removed_can_be_invited_again(world):
    # Arrange
    world.client("asked").post(f"/invitations/{world.invitation.token}/accept/")
    row = ProjectMembership.objects.get(user=world.people["asked"])
    world.post("manager", "settings/members/remove/", {"member": row.pk})
    data = {
        "action": "add_collaborator",
        "collaborator_username": _name(world, "asked"),
        "collaborator_role": "viewer",
    }
    # Act
    world.post("manager", "settings/", data)
    # Assert
    assert world.project.invitations.filter(status="pending").count() == 1


@pytest.mark.parametrize("typed", ["", "p", "owner/p", "P"])
@pytest.mark.parametrize("place", ["settings/", "delete/"])
def test_deleting_asks_for_the_typed_name(world, place, typed):
    # Arrange
    before = world.state()
    data = {"action": "delete_repository", "confirmation": typed}
    # Act
    world.post("manager", place, data)
    # Assert
    assert world.state() == before


def test_a_key_in_the_project_stops_who_manages_too(world):
    # Arrange
    folder = get_user_base_path(world.people["owner"]) / "p"
    folder.mkdir(parents=True, exist_ok=True)
    key = "ghp_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5"
    (folder / "notes.txt").write_text(f"token = {key}\n")
    data = {"action": "update_visibility", "visibility": "public"}
    # Act
    answer = world.post("manager", "settings/", data)
    # Assert
    assert (world.project.visibility, answer["Location"]) == (
        "private",
        f"{world.base}settings/keys/",
    )


def test_a_notebook_that_does_not_stop_stops_the_deletion(world):
    # Arrange
    ProjectService.objects.create(
        project=world.project,
        user=world.people["owner"],
        service_type="jupyter",
        status="running",
        port=10000,
        config={"isolation": ISOLATION_MARKER, "slurm_job_id": "1"},
    )
    # Act
    world.post("manager", *ACTS["delete on its page"](world))
    # Assert
    assert world.state() != "deleted"


# --- the owner is told --------------------------------------------------------


def _do(world, name, act, capture):
    """*act* by *name*, with what follows once it is saved."""
    with capture(execute=True):
        return world.post(name, *ACTS[act](world))


@pytest.mark.parametrize(
    "act, words",
    [
        (
            "publish",
            ("made your project {p} public.", "プロジェクト {p} を公開しました。"),
        ),
        ("delete on its page", ("deleted your project {p}.", "{p} を削除しました。")),
    ],
)
def test_the_owner_reads_what_somebody_else_did(
    world, django_capture_on_commit_callbacks, act, words
):
    # Arrange
    owner = world.people["owner"]
    # Act
    _do(world, "manager", act, django_capture_on_commit_callbacks)
    # Assert
    (letter,) = mail.outbox
    said = [word.format(p=_whole(world)) in letter.body for word in words]
    assert (letter.to, _name(world, "manager") in letter.body, said) == (
        [owner.email],
        True,
        [True, True],
    )


@pytest.mark.parametrize("act", ["publish", "delete on its page"])
def test_nobody_writes_to_the_owner_about_their_own_act(
    world, django_capture_on_commit_callbacks, act
):
    # Arrange
    name = "owner"
    # Act
    _do(world, name, act, django_capture_on_commit_callbacks)
    # Assert
    assert mail.outbox == []


def test_what_changes_nothing_is_not_told(world, django_capture_on_commit_callbacks):
    # Arrange
    data = {"action": "update_visibility", "visibility": "private"}
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        world.post("manager", "settings/", data)
    # Assert
    assert (
        mail.outbox,
        GuestAccessEvent.objects.filter(action="visibility_changed").count(),
    ) == ([], 0)


def test_the_owner_is_told_once(world, django_capture_on_commit_callbacks):
    # Arrange
    _do(world, "manager", "publish", django_capture_on_commit_callbacks)
    event = GuestAccessEvent.objects.get(action="visibility_changed")
    # Act
    act_mail.tell_owner(event.pk, world.people["owner"])
    # Assert
    assert len(mail.outbox) == 1


def test_a_mail_that_did_not_go_out_is_tried_again(
    world, settings, django_capture_on_commit_callbacks
):
    # Arrange
    settings.EMAIL_BACKEND = "no.such.Backend"
    _do(world, "manager", "publish", django_capture_on_commit_callbacks)
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    event = GuestAccessEvent.objects.get(action="visibility_changed")
    # Act
    act_mail.tell_owner(event.pk, world.people["owner"])
    # Assert
    assert len(mail.outbox) == 1


# --- the record ---------------------------------------------------------------


@pytest.mark.parametrize(
    "act, action",
    [
        ("invite a member", "member_invited"),
        ("cancel an invitation", "invitation_cancelled"),
        ("raise a role", "role_changed"),
        ("remove a member", "member_removed"),
        ("invite a guest", "invite_created"),
        ("cancel a guest's invite", "access_revoked"),
        ("publish", "visibility_changed"),
        ("describe", "description_changed"),
        ("delete in the settings", "project_deleted"),
        ("delete on its page", "project_deleted"),
    ],
)
def test_the_record_names_who_did_it(world, act, action):
    # Arrange
    before = set(GuestAccessEvent.objects.values_list("pk", flat=True))
    # Act
    world.post("manager", *ACTS[act](world))
    # Assert
    new = GuestAccessEvent.objects.exclude(pk__in=before).filter(action=action)
    assert [event.user for event in new] == [world.people["manager"]]


def test_the_record_outlives_the_project(world):
    # Arrange
    world.post("manager", *ACTS["delete on its page"](world))
    # Act
    event = GuestAccessEvent.objects.get(action="project_deleted")
    # Assert
    assert (event.project, event.detail["project"], event.detail["by"]) == (
        None,
        _whole(world),
        _name(world, "manager"),
    )


def test_leaving_is_recorded_as_leaving(world):
    # Arrange
    data = member_data(world, "manager")
    # Act
    world.post("manager", "settings/members/remove/", data)
    # Assert
    assert GuestAccessEvent.objects.filter(action="member_left").count() == 1


def test_who_steps_down_is_led_out_of_the_settings(world):
    # Arrange
    data = member_data(world, "manager", role="viewer")
    # Act
    answer = world.post("manager", "settings/members/role/", data)
    # Assert
    assert answer.json()["next"] == world.base


# --- what the page offers -----------------------------------------------------


def _offered(world, name) -> dict:
    page = world.client(name).get(world.base + "settings/").content.decode()
    return {
        whose: f'data-member-role="{row.pk}"' in page
        for whose, row in world.rows.items()
        if whose in ("manager", "other_manager", "editor", "former_manager")
    }


@pytest.mark.parametrize(
    "name, other", [("owner", True), ("manager", False), ("other_manager", True)]
)
def test_the_menu_stands_where_it_works(world, name, other):
    # Arrange
    expected = {
        "manager": name != "other_manager",
        "other_manager": other,
        "editor": True,
        "former_manager": False,
    }
    # Act
    offered = _offered(world, name)
    # Assert
    assert offered == expected


@pytest.mark.parametrize("name, offered", [("owner", True), ("manager", False)])
def test_copying_and_renaming_are_offered_to_the_owner(world, name, offered):
    # Arrange
    client = world.client(name)
    # Act
    page = client.get(world.base + "settings/").content.decode()
    # Assert
    assert ("data-project-copy" in page, "required readonly" not in page) == (
        offered,
        offered,
    )


def test_the_name_to_type_is_the_owners(world):
    # Arrange
    client = world.client("manager")
    # Act
    page = client.get(world.base + "settings/").content.decode()
    # Assert
    assert f'data-confirm-text="{_whole(world)}"' in page


# --- running code -------------------------------------------------------------


@pytest.mark.parametrize("view", ["api_execute_script", "api_execute_command"])
@pytest.mark.parametrize("name", ["viewer", "commenter", "guest_viewer", "stranger"])
def test_who_may_not_edit_runs_nothing(world, view, name):
    # Arrange
    data = {"project_id": world.pk, "path": "a.py", "args": "x", "command": "true"}
    request = RequestFactory().post("/", json.dumps(data), "application/json")
    request.user = world.people[name]
    # Act
    answer = getattr(execution, view)(request)
    # Assert
    assert (answer.status_code, json.loads(answer.content)) == (
        403,
        {"error": "Unauthorized"},
    )


def test_a_home_project_is_neither_published_nor_deleted(world):
    # Arrange
    Project.objects.filter(pk=world.pk).update(is_home=True)
    before = world.state()
    # Act
    for act in ("publish", "delete in the settings", "delete on its page"):
        world.post("manager", *ACTS[act](world))
    # Assert
    assert world.state() == before
