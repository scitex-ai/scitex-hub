"""「資料を残して最初からやり直す」: what the apps made goes, everything else stays.

Every call goes over HTTP through the Hub's middleware and URLconf, with real
users, a real Git repository under a temporary ``BASE_DIR`` and a real app
installed beside the Hub (``start_over_test_api``) that declares what it makes.
"""

# ruff: noqa: F811 - pytest fixtures are named twice
from __future__ import annotations

import json
import threading

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings

pytest.importorskip("scitex_sdk.made", reason="this SciTeX SDK has no `made` yet")

from apps.infra.accounts_app.models.api_key import APIKey  # noqa: E402
from apps.infra.llm_app.models import ChatMessage, ChatSession  # noqa: E402
from apps.infra.project_app.models import ProjectMembership  # noqa: E402
from apps.infra.project_app.services import project_work, start_over  # noqa: E402
from tests.apps.hub_api.start_over_hub import (  # noqa: E402, F401
    ARTICLE,
    HANDLE,
    KEPT,
    START,
    client,
    files,
    hub,
    owner,
    post,
    project,
    root,
    start,
)
from tests.apps.hub_api.test_project_reset import (  # noqa: E402
    commit_count,
    git,
    write,
)
from tests.mfa_session import force_login_with_mfa  # noqa: E402

pytestmark = pytest.mark.django_db(transaction=True)


# -- what goes and what stays ------------------------------------------------


def test_only_what_an_app_declared_goes(client, root):
    # Arrange: the project as it is
    # Act
    answer = start(client)
    # Assert
    assert (answer.status_code, files(root)) == (
        200,
        [
            ".scitex/grades.yaml",
            ".scitex/maker/notes.txt",
            ".scitex/maker/published/1/index.html",
            ".scitex/maker/runs/scanned/scans/1.pdf",
            "README.md",
            "data/forms.csv",
        ],
    )


def test_the_dialog_names_both_lists(client, root):
    # Arrange: the project as it is
    # Act
    plan = post(client, START, dry_run=True).json()["data"]
    # Assert
    assert (
        [(g["label"], g["edited"], g["paths"]) for g in plan["goes"]],
        [(g["label"], g["paths"]) for g in plan["published"]],
        [(s["path"], s["reason"]) for s in plan["stays"]],
        plan["others"],
    ) == (
        [
            ("Articles", True, [".scitex/maker/articles"]),
            ("Runs", False, [".scitex/maker/runs/r1"]),
            ("Report", False, ["report"]),
        ],
        [("Published articles", [".scitex/maker/published"])],
        [(".scitex/maker/runs/scanned", "It holds the only copy of the forms.")],
        ["README.md", "data"],
    )


def test_what_stays_in_a_published_thing_is_not_listed_and_stays_when_picked(
    client, root
):
    # Arrange
    record = ".scitex/maker/published/1/part/source.json"
    write(root, record, "{}")
    # Act
    plan = post(client, START, dry_run=True).json()["data"]
    start(client, paths=[".scitex/maker/published"])
    # Assert
    left = [name for name in files(root) if "/published/" in name]
    assert (record in plan["confirm_text"], plan["stays_count"], left) == (
        False,
        1,
        [record],
    )


def test_looking_changes_nothing(client, root):
    # Arrange
    before = files(root), git(root, "status", "--porcelain")
    # Act
    post(client, START, dry_run=True)
    # Assert
    assert (files(root), git(root, "status", "--porcelain")) == before


def test_only_the_ticked_things_go_published_ones_too(client, root):
    # Arrange: the project as it is
    # Act
    start(client, paths=[".scitex/maker/published"])
    # Assert
    assert (
        (root / ".scitex/maker/published").exists(),
        (root / ARTICLE).exists(),
        (root / "report").exists(),
    ) == (False, True, True)


@pytest.mark.parametrize(
    "path", ["data", "../other", ".git", ".scitex/maker/runs/scanned"]
)
def test_a_path_that_was_not_offered_is_refused_and_nothing_goes(client, root, path):
    # Arrange
    before = files(root)
    # Act
    answer = start(client, paths=["report", path])
    # Assert
    assert (answer.status_code, answer.json()["code"], files(root)) == (
        409,
        "hub.nothing_to_take",
        before,
    )


def test_a_thing_the_app_cannot_judge_stays(client, root):
    # Arrange
    write(root, ".scitex/maker/runs/r1/broken.json", "")
    # Act
    start(client)
    # Assert
    assert (root / ".scitex/maker/runs/r1/out.json").exists()


def test_deeper_source_records_and_nested_repositories_stay_inside_a_made_folder(client, root):
    # Arrange
    write(root, "report/deep/source.json", "{}")
    (root / "report" / "own").mkdir()
    git(root / "report" / "own", "init", "-q")
    write(root, "report/own/a.txt", "mine")
    write(root, "report/deep/b.txt", "made")
    # Act
    start(client)
    # Assert
    left = [name for name in files(root) if name.startswith("report/")]
    assert left == ["report/deep/source.json", "report/own/a.txt"]


def test_a_made_folder_with_nothing_but_what_stays_is_not_offered(client, root):
    # Arrange
    write(root, "report/deep/source.json", "{}")
    (root / "report" / "index.html").unlink()
    # Act
    plan = post(client, START, dry_run=True).json()["data"]
    # Assert
    assert "Report" not in [group["label"] for group in plan["goes"]]


def test_a_star_does_not_stand_for_a_name_that_begins_with_a_dot(client, root):
    # Arrange: an app's lock beside its runs.
    lock = ".scitex/maker/runs/.update.sqlite3"
    write(root, lock, "")
    # Act
    start(client)
    # Assert
    assert ((root / lock).exists(), (root / ".scitex/maker/runs/r1").exists()) == (
        True,
        False,
    )


def test_a_link_goes_as_a_link_and_its_target_is_not_touched(client, root, tmp_path):
    # Arrange
    outside = tmp_path / "outside"
    write(outside, "keep.txt", "not of this project")
    (root / ".scitex/maker/runs/linked").symlink_to(outside)
    (root / "report" / "inner").symlink_to(outside)
    # Act
    start(client)
    # Assert
    assert (
        (root / ".scitex/maker/runs/linked").is_symlink(),
        (outside / "keep.txt").read_text(),
    ) == (False, "not of this project")


def test_a_made_place_behind_a_link_is_left_alone(client, root, tmp_path):
    # Arrange
    outside = tmp_path / "outside"
    write(outside, "articles/1.md", "somebody else's")
    (root / ".scitex/maker").rename(tmp_path / "maker-before")
    (root / ".scitex/maker").symlink_to(outside)
    # Act
    start(client)
    # Assert
    assert (outside / "articles/1.md").read_text() == "somebody else's"


def test_a_project_folder_that_is_a_link_is_refused(client, root, tmp_path):
    # Arrange
    root.rename(tmp_path / "somewhere")
    root.symlink_to(tmp_path / "somewhere")
    # Act
    answer = start(client)
    # Assert
    assert (answer.status_code, (root / "report/index.html").exists()) == (422, True)


# -- git and the conversation ------------------------------------------------


def test_tracked_files_that_go_are_one_commit_and_staged_work_stays_staged(
    client, root
):
    # Arrange
    before = commit_count(root)
    write(root, "data/new.csv", "1\n")
    git(root, "add", "data/new.csv")
    # Act
    start(client)
    # Assert
    assert (
        commit_count(root) - before,
        git(root, "log", "-1", "--format=%s").strip(),
        git(root, "show", "--format=", "--name-status", "HEAD").split("\n")[:2],
        git(root, "diff", "--cached", "--name-only").split(),
    ) == (
        1,
        "Start over, keep sources",
        [f"D\t{ARTICLE}", "D\treport/index.html"],
        ["data/new.csv"],
    )


def test_a_made_file_that_was_staged_but_never_committed_leaves_the_index(client, root):
    # Arrange
    write(root, "report/new.html", "new")
    git(root, "add", "report/new.html")
    # Act
    start(client)
    # Assert
    assert git(root, "ls-files", "report") == ""


def test_the_ai_chat_of_the_project_starts_anew(client, root, owner):
    # Arrange
    chat = ChatSession.objects.create(user=owner, title="about lab")
    ChatMessage.objects.create(
        session=chat, role="user", text="x", history_scope=json.dumps(["d", HANDLE])
    )
    # Act
    start(client)
    # Assert
    chat.refresh_from_db()
    assert chat.is_archived


# -- all or nothing ----------------------------------------------------------


def test_when_git_refuses_everything_is_back_in_its_place(client, root, project):
    # Arrange: another git at work in the project holds its index.
    before = files(root), git(root, "status", "--porcelain")
    (root / ".git" / "index.lock").write_text("")
    # Act
    answer = start(client)
    # Assert
    (root / ".git" / "index.lock").unlink()
    assert (
        answer.status_code,
        answer.json()["code"],
        (files(root), git(root, "status", "--porcelain")),
        start_over.kept_runs(project),
    ) == (500, "hub.start_over_failed", before, [])


def test_of_two_requests_at_once_one_does_it_and_both_answers_are_clear(
    root, project, owner
):
    # Arrange
    ready, answers = threading.Barrier(2), []

    def ask():
        from django.db import connection

        mine = Client()
        mine.force_login(owner)
        ready.wait()
        answers.append(start(mine).status_code)
        connection.close()

    threads = [threading.Thread(target=ask) for _ in range(2)]
    # Act
    [t.start() for t in threads]
    [t.join() for t in threads]
    # Assert
    assert (sorted(answers), len(start_over.kept_runs(project))) == ([200, 409], 1)


# -- while work is running ---------------------------------------------------


def test_while_work_runs_nothing_happens(client, root, project):
    # Arrange
    before = files(root)
    # Act
    with project_work.working(project):
        looked = post(client, START, dry_run=True).json()["data"]["busy"]
        answer = start(client)
    # Assert
    assert (bool(looked), answer.status_code, answer.json()["code"], files(root)) == (
        True,
        409,
        "hub.project_busy",
        before,
    )


def test_a_writing_request_to_an_app_holds_the_project_until_it_is_answered(
    root, project, owner
):
    # Arrange
    from django.test import RequestFactory

    from apps.infra.project_app.middleware_project_work import ProjectWorkMiddleware

    owner.profile.last_active_repository = project
    owner.profile.save()
    seen = []

    def app(request):
        try:
            with project_work.alone(project.pk):
                seen.append("free")
        except project_work.ProjectBusy:
            seen.append("busy")

    middleware = ProjectWorkMiddleware(app)
    # Act
    for request in (
        RequestFactory().post("/apps/seri/run/"),
        RequestFactory().get("/apps/seri/"),
        RequestFactory().post("/apps/llm/api/chat/stream/"),
    ):
        request.user = owner
        middleware(request)
    # Assert
    assert seen == ["busy", "free", "free"]


def test_a_job_that_waits_for_a_worker_counts_as_work(client, root, project, owner):
    # Arrange
    from apps.infra.platform_app.models import PlatformJob

    PlatformJob.objects.create(app_name="a", job_name="b", project=project, owner=owner)
    # Act
    answer = start(client)
    # Assert
    assert answer.json()["code"] == "hub.project_busy"


# -- who ---------------------------------------------------------------------


def _member(project, name, **kwargs):
    user = User.objects.create_user(name, **kwargs)
    ProjectMembership.objects.create(
        project=project, user=user, permission_level="write"
    )
    client = Client()
    force_login_with_mfa(client, user)
    return client


@pytest.mark.parametrize(("staff", "status"), [(False, 403), (True, 200)])
def test_a_member_may_only_when_staff(root, project, staff, status):
    # Arrange
    member = _member(project, "so-member", is_staff=staff)
    # Act
    answer = start(member)
    # Assert
    assert (answer.status_code, (root / "report").exists()) == (status, not staff)


@pytest.mark.parametrize(
    ("body", "status"), [({"dry_run": True}, 200), ({"confirm": HANDLE}, 403)]
)
def test_a_program_with_a_key_may_look_but_a_person_has_to_do_it(
    root, owner, body, status
):
    # Arrange
    _row, raw = APIKey.create_key(owner, "agent", scopes=["hub:projects:write"])
    # Act
    answer = Client().post(
        START,
        json.dumps({"project": HANDLE, **body}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )
    # Assert
    assert (answer.status_code, (root / "report").exists()) == (status, True)


def test_without_naming_the_project_nothing_goes(client, root):
    # Arrange: the project as it is
    # Act
    answer = post(client, START, confirm="so-owner/other")
    # Assert
    assert (answer.json()["code"], (root / "report").exists()) == (
        "hub.confirmation_mismatch",
        True,
    )


def test_switched_off_it_does_not_exist(client, root):
    # Arrange: the project as it is
    # Act
    with override_settings(SCITEX_HUB_PROJECT_START_OVER_ENABLED=False):
        answers = [
            start(client).status_code,
            client.get(KEPT, {"project": HANDLE}).status_code,
        ]
    # Assert
    assert (answers, (root / "report").exists()) == ([404, 404], True)


# -- what an app declares ----------------------------------------------------


def test_what_lies_in_something_that_stays_stays_with_it(root):
    # Arrange
    from scitex_sdk.made import Made

    from apps.infra.project_app.services.safe_move import open_folder
    from apps.infra.project_app.services.start_over._plan import look_through

    declared = (
        Made("report", "Report", keep=lambda _root, _path: "Wanted."),
        Made("report/index.html", "Page"),
        Made("data", "Public data", published=True),
        Made("data/forms.csv", "Forms"),
    )
    # Act
    with open_folder(root) as folder:
        plan = look_through(root, folder, declared)
    # Assert
    assert (
        plan.goes,
        [t.path for t in plan.published],
        [t.path for t in plan.stays],
    ) == ([], ["data"], ["report"])


def test_an_app_built_without_it_declares_nothing():
    # Arrange
    class Before:
        """A plugin of an SDK that has no ``made``."""

        places = ()

    # Act
    declared = start_over.made_of([Before()])
    # Assert
    assert declared == ()
