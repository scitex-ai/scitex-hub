"""After a rename the Git server forwards the old name. A change never follows it.

"study" is renamed to "study-2", and a new project "study" is made. Whatever the Hub
then does to "study" must not reach study-2: not its deletion, not its visibility.
The server here is a real one that answers with 307, as Gitea does.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from django.contrib.auth.models import User

from apps.infra.gitea_app.api_client import GiteaAPIError, GiteaClient
from apps.infra.gitea_app.models import GitAccount
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.repository_health_service import (
    RepositoryHealthChecker,
)


class Forwarding:
    """Ada's repositories, and the former names that lead to them."""

    def __init__(self):
        self.repositories = {"study-2": {"id": 7, "private": True}}
        self.former = {"study": "study-2"}
        self.changes: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self, code, body=None, to=None):
                data = json.dumps(body or {}).encode()
                self.send_response(code)
                if to:
                    self.send_header("Location", to)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def handle_one(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                parts = self.path.strip("/").split("/")  # api v1 repos ada <name> ...
                if parts[2:] == ["users", "ada"]:
                    ada = {"id": 1, "login": "ada", "is_admin": False}
                    return self.answer(200, ada)
                if parts[2] == "users":
                    listed = [outer.described(n) for n in outer.repositories]
                    return self.answer(200, listed)
                if parts[2] in ("admin", "user"):  # a repository is made
                    outer.repositories[body["name"]] = {"private": body["private"]}
                    outer.repositories[body["name"]]["id"] = len(outer.repositories)
                    return self.answer(201, outer.described(body["name"]))
                name, rest = parts[4].lower(), parts[5:]
                if name in outer.former:
                    there = "/".join([outer.former[name], *rest])
                    return self.answer(307, to=f"/api/v1/repos/ada/{there}")
                if name not in outer.repositories:
                    return self.answer(404, {"message": "not found"})
                if self.command != "GET":
                    outer.changes.append((self.command, name))
                if self.command == "PATCH":
                    outer.repositories[name].update(body)
                if self.command == "DELETE" and not rest:
                    del outer.repositories[name]
                    return self.answer(204)
                return self.answer(200, outer.described(name))

            do_GET = do_PATCH = do_DELETE = do_PUT = do_POST = handle_one  # noqa: N815

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}"

    def described(self, name):
        known = {"name": name, "full_name": f"ada/{name}", "html_url": f"http://x/ada/{name}"}
        return {**self.repositories[name], **known}


@pytest.fixture
def server(settings):
    server = Forwarding()
    settings.GITEA_URL = server.url
    settings.GITEA_TOKEN = "for-the-tests"
    yield server
    server.http.shutdown()
    server.http.server_close()


CHANGES = {
    "delete": lambda c: c.delete_repository("ada", "study"),
    "rename": lambda c: c.update_repository("ada", "study", name="other"),
    "make public": lambda c: c.update_repository("ada", "study", private=False),
    "add a person": lambda c: c.add_collaborator("ada", "study", "grace"),
    "remove a person": lambda c: c.remove_collaborator("ada", "study", "grace"),
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=list(CHANGES))
def test_a_change_does_not_follow_the_former_name(server, change):
    # Arrange
    client = GiteaClient()
    # Act
    try:
        change(client)
        refused = False
    except GiteaAPIError:
        refused = True
    # Assert
    assert (refused, server.changes) == (True, [])


def test_a_former_name_is_not_a_repository(server):
    # Arrange
    client = GiteaClient()
    # Act
    # Assert
    with pytest.raises(GiteaAPIError, match="not found"):
        client.get_repository("ada", "study")


@pytest.mark.parametrize("name", ["study-2", "Study-2"])
def test_capitals_do_not_make_another_repository(server, name):
    # Arrange
    client = GiteaClient()
    # Act
    found = client.get_repository("ada", name)
    # Assert
    assert found["id"] == 7


def test_deleting_compares_the_id(server):
    # Arrange
    client = GiteaClient()
    # Act
    # Assert
    with pytest.raises(GiteaAPIError, match="another repository"):
        client.delete_repository("ada", "study-2", expected_id=8)


@pytest.fixture
def ada(db):
    user = User.objects.create_user("ada", "ada@example.org")
    GitAccount.objects.create(user=user, account_id=1)
    return user


def _project(ada, **fields):
    row = Project(owner=ada, visibility="private", **fields)
    Project.objects.bulk_create([row])
    return Project.objects.get(slug=fields["slug"])


@pytest.mark.parametrize("name", ["study", "study-2", "STUDY-2"])
def test_cleaning_up_an_old_page_deletes_no_repository_in_use(server, ada, name):
    # Arrange
    _project(ada, name="s", slug="s", gitea_repo_name="study-2", gitea_repo_id=7)
    # Act
    done, _message = RepositoryHealthChecker(ada).delete_orphaned_repository(name)
    # Assert
    assert (done, list(server.repositories)) == (False, ["study-2"])


def test_an_unused_repository_can_be_deleted(server, ada):
    # Arrange
    # Act
    done, _message = RepositoryHealthChecker(ada).delete_orphaned_repository("study-2")
    # Assert
    assert (done, server.repositories) == (True, {})


def test_making_the_new_project_public_leaves_the_renamed_one_private(server, ada):
    # Arrange: as it was linked before, to the address that was forwarded.
    project = _project(ada, name="n", slug="study", gitea_repo_url="http://x/study-2")
    project.visibility = "public"
    # Act
    project.save()
    # Assert
    assert server.repositories["study-2"]["private"] is True


def test_a_projects_own_repository_changes_with_it(server, ada):
    # Arrange: its repository has another name than the project.
    project = _project(
        ada, name="s", slug="s", gitea_repo_name="study-2", gitea_repo_id=7
    )
    project.visibility = "public"
    # Act
    project.save()
    # Assert
    assert server.repositories["study-2"]["private"] is False


@pytest.mark.parametrize(("known_id", "left"), [(7, []), (8, ["study-2"])])
def test_deleting_a_project_deletes_its_own_repository_only(
    server, ada, known_id, left
):
    # Arrange
    project = _project(
        ada,
        name="s",
        slug="s",
        gitea_repo_name="study-2",
        gitea_repo_url="http://x/",
        gitea_repo_id=known_id,
    )
    # Act
    project.delete()
    # Assert
    assert list(server.repositories) == left


def test_a_project_without_an_id_changes_no_repository(server, ada):
    # Arrange: linked by the address only, "Study-2" for us is study-2 for Gitea.
    _project(ada, name="s", slug="study-2", gitea_repo_name="study-2", gitea_repo_id=7)
    other = _project(ada, name="S", slug="Study-2", gitea_repo_url="http://x/study-2")
    other.visibility = "public"
    # Act
    other.save()
    # Assert
    assert server.changes == []


def test_a_new_project_does_not_take_over_a_repository(server, ada):
    # Arrange
    _project(ada, name="s", slug="study-2", gitea_repo_name="study-2", gitea_repo_id=7)
    # Act
    new = Project.objects.create(name="S", slug="Study-2", owner=ada)
    # Assert
    new.refresh_from_db()
    assert (new.gitea_repo_url, new.gitea_clone_url, server.changes) == ("", "", [])


def test_sync_does_not_bring_the_repository_of_another_project(server, ada, settings, tmp_path):
    # Arrange
    settings.BASE_DIR = tmp_path
    _project(ada, name="s", slug="study-2", gitea_repo_name="study-2", gitea_repo_id=7)
    _project(ada, name="S", slug="Study-2")
    # Act
    done, message = RepositoryHealthChecker(ada).sync_repository("Study-2")
    # Assert
    assert (done, "belongs to the project" in message) == (False, True)


@pytest.fixture
def empty_server(server, settings, tmp_path):
    """A server that makes repositories, real ones on this disk."""
    settings.BASE_DIR = tmp_path / "hub"
    server.repositories, server.former = {}, {}
    server.disk = tmp_path / "disk"
    return server


def _paper(ada, tmp_path, **fields):
    folder = tmp_path / "hub/data/users/ada/proj/paper"
    folder.mkdir(parents=True)
    (folder / "results.csv").write_text("the only copy")
    return _project(ada, name="p", slug="paper", **fields), folder


@pytest.mark.parametrize(
    "former",
    [
        {},
        {"gitea_repo_url": "http://x/visitor-3/default", "gitea_repo_id": 99},
        {"gitea_repo_url": "http://x/visitor-3/default"},
    ],
    ids=["never had one", "came from another account", "only an address"],
)
def test_sync_gives_a_project_its_own_repository(empty_server, ada, tmp_path, former):
    # Arrange
    project, folder = _paper(ada, tmp_path, **former)
    # Act
    RepositoryHealthChecker(ada).sync_repository("paper")
    # Assert: the clone needs a real server, the record does not.
    project.refresh_from_db()
    assert (
        project.gitea_repo_id,
        project.gitea_repo_url,
        empty_server.repositories["paper"]["private"],
        (folder / "results.csv").read_text(),
    ) == (1, "http://x/ada/paper", True, "the only copy")


def test_a_project_without_a_history_is_not_called_healthy(server, ada, tmp_path, settings):
    # Arrange
    settings.BASE_DIR = tmp_path / "hub"
    _paper(ada, tmp_path, gitea_repo_name="study-2", gitea_repo_id=7)
    # Act
    issues, _stats = RepositoryHealthChecker(ada).check_all_repositories()
    # Assert
    assert [issue.issue_type for issue in issues] == ["missing_directory"]


def test_a_history_that_is_only_in_the_folder_is_left_alone(empty_server, ada, tmp_path):
    # Arrange
    _project_row, folder = _paper(ada, tmp_path)
    (folder / ".git").mkdir()
    # Act
    done, message = RepositoryHealthChecker(ada).sync_repository("paper")
    # Assert
    assert (done, "Nothing was changed" in message, empty_server.repositories) == (
        False,
        True,
        {},
    )


# EOF
