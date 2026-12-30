"""A failed creation removes only what it made, also when the Git server is slow.

"study" is a repository from before that no project uses: perhaps all that is left
of somebody's work. Whatever goes wrong while a project of the same name is made,
it stays. What the attempt itself asked for is taken over, or removed.
"""

import contextlib
import shutil
from datetime import datetime, timedelta, timezone

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.gitea_app.api_client import GiteaAPIError, GiteaClient
from apps.infra.gitea_app.services.gitea_sync_service import ensure_gitea_user_exists
from apps.infra.llm_app.assistant.small_tools import setup
from apps.infra.project_app.models import Project, ProjectCopy
from apps.infra.project_app.services import repository_request as service
from apps.infra.project_app.services.project_copy._run import run_copy
from apps.infra.project_app.services.project_creation import (
    discard_failed_creation,
    user_project_path,
)
from apps.infra.project_app.services.project_git import bring
from apps.infra.project_app.views.projects.create_helpers import (
    LOCAL_CREATION_TABS,
    verify_gitea_availability,
)
from tests._git_server import GitServer

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def server(settings, tmp_path):
    settings.BASE_DIR = tmp_path
    with GitServer() as running:
        settings.GITEA_URL = running.url
        settings.GITEA_TOKEN = "t"  # pragma: allowlist secret
        yield running


@pytest.fixture
def ada(server):
    user = User.objects.create_user("ada", "ada@example.org")
    ensure_gitea_user_exists(user)
    server.changes.clear()
    return user


@pytest.fixture
def before(server, ada):
    """Ada's repository from before, which no project uses."""
    return server.repository("ada", "study")


def _is_there(server, name="study"):
    return server.repositories.get(("ada", name))


def _stamp(ago=0):
    made = datetime.now(timezone.utc) - timedelta(seconds=ago)
    return made.strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_project(user, name="study"):
    init_type, template_type = LOCAL_CREATION_TABS["minimal"]
    client = Client()
    client.force_login(user)
    form = {
        "name": name,
        "init_type": init_type,
        "template_type": template_type,
        "project_type": "local",
        "visibility": "private",
    }
    return client.post("/new/", form)


def _deletions(server):
    return [path for method, path in server.changes if method == "DELETE"]


# ── a repository from before stays ─────────────────────────────────────


@pytest.mark.parametrize("fault", ["error", "silent"])
def test_no_answer_about_a_name_does_not_mean_that_it_is_free(server, ada, fault):
    # Arrange
    server.trouble.append(["GET", "/repos/", fault, 1])
    # Act
    _free, words = verify_gitea_availability(None, ada, "study")
    # Assert
    assert words, "the person is told that the name was not looked up"


@pytest.mark.parametrize("fault", ["error", "silent"])
def test_it_survives_a_new_project_when_the_first_answer_failed(
    server, ada, before, fault
):
    # Arrange
    server.trouble.append(["GET", "/repos/ada/study", fault, 1])
    # Act
    _new_project(ada)
    # Assert
    assert (_is_there(server), _deletions(server)) == (before, [])


def test_nothing_is_asked_for_while_the_server_does_not_answer(server, ada, before):
    # Arrange
    server.trouble.append(["GET", "/repos/ada/study", "silent", 99])
    # Act
    _new_project(ada)
    # Assert
    assert server.changes == []


def test_it_survives_the_assistants_first_project(server, ada):
    # Arrange
    there = server.repository("ada", "my-first-study")
    # Act
    setup._new_project(ada)
    # Assert
    assert (_is_there(server, "my-first-study"), _deletions(server)) == (there, [])


def test_it_survives_a_copy_that_fails(server, ada, before):
    # Arrange: the source's history is broken, so the copy fails half way
    grace = User.objects.create_user("grace")
    source = Project(name="study", slug="study", owner=grace)
    Project.objects.bulk_create([source])
    folder = user_project_path(grace, "study")
    folder.mkdir(parents=True)
    bring.create(folder)
    (folder / ".git/refs/heads/main").write_text("1" * 40 + "\n")
    (folder / ".git/HEAD").write_text("ref: refs/heads/main\n")
    shutil.rmtree(folder / ".git/objects")
    (folder / ".git/objects").mkdir()
    copy = ProjectCopy.objects.create(
        source=source,
        target_owner=ada,
        source_label="grace/study",
        target_label="ada/study",
    )
    # Act
    done = run_copy(copy.pk)
    # Assert
    kept = (_is_there(server), _deletions(server))
    assert (done.status, kept) == ("failed", (before, []))


# ── what this attempt asked for ────────────────────────────────────────


def _asked(user, name="study"):
    """A project whose request for a repository got no answer just now."""
    project = Project(name=name, slug=name, owner=user)
    Project.objects.bulk_create([project])
    project._repository_asked_at = datetime.now(timezone.utc)
    return project


def test_one_that_arrives_after_the_time_limit_is_taken_over(server, ada):
    # Arrange
    server.slow_to_make = True
    # Act
    project = Project.objects.create(name="study", slug="study", owner=ada)
    # Assert
    project.refresh_from_db()
    assert project.gitea_repo_id == _is_there(server)["id"]


def test_one_that_arrives_after_the_project_was_given_up_is_removed(
    server, ada, tmp_path
):
    # Arrange
    project = _asked(ada)
    server.repository("ada", "study", created=_stamp(), commits=1)
    # Act
    discard_failed_creation(project, tmp_path / "none")
    # Assert
    assert (_is_there(server), _deletions(server)) == (None, ["/repos/ada/study"])


@pytest.mark.parametrize(
    "why",
    ["made before", "holds work", "is another project's", "nobody asked for it"],
)
def test_any_other_of_the_name_is_neither_taken_nor_removed(server, ada, tmp_path, why):
    # Arrange
    project = _asked(ada)
    repo = server.repository(
        "ada",
        "study",
        created=_stamp(60 if why == "made before" else 0),
        commits=5 if why == "holds work" else 1,
    )
    if why == "is another project's":
        other = Project(name="x", slug="x", owner=ada, gitea_repo_id=repo["id"])
        Project.objects.bulk_create([other])
    if why == "nobody asked for it":
        project._repository_asked_at = None
    # Act
    taken = service.arrived(project, GiteaClient(), pause=0)
    discard_failed_creation(project, tmp_path / "none")
    # Assert
    assert (taken, _is_there(server), _deletions(server)) == (None, repo, [])


def _ask(project):
    with contextlib.suppress(GiteaAPIError):
        service.ask_for_repository(
            project, GiteaClient(), pause=0, name="study", owner="ada"
        )


def test_a_clear_no_leaves_nothing_to_look_for(server, ada, before):
    # Arrange
    project = _asked(ada)
    # Act
    _ask(project)
    # Assert
    assert (project._repository_asked_at, _is_there(server)) == (None, before)


def test_the_same_name_works_again_after_a_failure(server, ada):
    # Arrange
    server.trouble.append(["POST", "/admin/users/ada/repos", "error", 1])
    project = _asked(ada)
    _ask(project)
    project.delete()
    # Act
    again = Project.objects.create(name="study", slug="study", owner=ada)
    # Assert
    again.refresh_from_db()
    assert again.gitea_repo_id == _is_there(server)["id"]


# EOF
