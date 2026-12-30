"""The shipped client (``scitex_hub.project.file_*`` and ``scitex-hub project files``)
works a project's files through the Hub's real ``/api/v1/hub/files``.

Nothing is patched: the Hub's own WSGI application is served over real HTTP
on a local port (a threaded ``wsgiref`` server; pytest-django's
``live_server`` would mark these as browser tests and skip them in the normal
run), the client sends with its own ``requests`` transport, and it finds the
server and the user's real API key in the environment
(``SCITEX_HUB_URL``, ``SCITEX_HUB_API_KEY``), as a user's shell would. Real
users, membership rows and a project directory under a temporary
``BASE_DIR``.
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server
from pathlib import Path

import pytest
from click.testing import CliRunner
from django.contrib.auth.models import User

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project, ProjectMembership

HANDLE = "fc-owner/lab"
PASSWORD = "TestPass123!"  # pragma: allowlist secret
SCOPES = ["hub:files:write", "hub:projects:read", "hub:users:read"]
ENV = ("SCITEX_HUB_URL", "SCITEX_HUB_API_KEY")


@contextmanager
def _signed_in(url, user, scopes=SCOPES):
    """The client's environment for ``user`` on ``url``; restored afterwards."""
    _row, raw = APIKey.create_key(user, "files-client", scopes=scopes)
    saved = {name: os.environ.get(name) for name in ENV}
    os.environ.update({"SCITEX_HUB_URL": url, "SCITEX_HUB_API_KEY": raw})
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class _ThreadedServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


@pytest.fixture
def hub_url():
    """The Hub's WSGI app on a free local port, for the length of one test."""
    from django.core.wsgi import get_wsgi_application

    server = make_server(
        "127.0.0.1",
        0,
        get_wsgi_application(),
        server_class=_ThreadedServer,
        handler_class=_QuietHandler,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def lab(settings, tmp_path, hub_url):
    """The owner's project ``lab`` (README.md, data/raw.csv), the owner signed in."""
    settings.BASE_DIR = Path(tmp_path)
    owner = User.objects.create_user(username="fc-owner", password=PASSWORD)
    project = Project.objects.create(
        slug="lab", owner=owner, name="lab", visibility="private"
    )
    root = tmp_path / "data" / "users" / "fc-owner" / "proj" / "lab"
    (root / "data").mkdir(parents=True)
    (root / "data" / "raw.csv").write_text("a,b\n1,2\n")
    (root / "README.md").write_text("# lab\n")
    with _signed_in(hub_url, owner):
        yield project, root


@pytest.fixture
def as_reader(lab, hub_url):
    """``lab`` with a read-only member signed in instead of the owner."""
    project, root = lab
    reader = User.objects.create_user(username="fc-reader", password=PASSWORD)
    ProjectMembership.objects.create(
        project=project, user=reader, permission_level="read"
    )
    with _signed_in(hub_url, reader):
        yield root


def _cli(*args):
    from scitex_hub._cli.project import project

    return CliRunner().invoke(project, list(args))


def _refusal_status(fn, *args, **kwargs):
    from scitex_hub._v1 import HubApiError

    try:
        fn(*args, **kwargs)
    except HubApiError as refused:
        return refused.status
    return None


DB = pytest.mark.django_db(transaction=True)


@DB
def test_the_client_lists_the_project_root(lab):
    # Arrange
    from scitex_hub.project import file_list

    # Act
    entries = file_list(HANDLE)

    # Assert
    assert [(e["path"], e["kind"]) for e in entries] == [
        ("README.md", "file"),
        ("data", "directory"),
    ]


@DB
def test_a_bare_slug_names_the_callers_own_project(lab):
    # Arrange
    from scitex_hub.project import file_list

    # Act
    entries = file_list("lab", prefix="data")

    # Assert
    assert [e["path"] for e in entries] == ["data/raw.csv"]


@DB
def test_a_created_file_holds_the_given_text(lab):
    # Arrange
    from scitex_hub.project import file_create

    _project, root = lab

    # Act
    file_create(HANDLE, "notes/todo.md", content="- read\n")

    # Assert
    assert (root / "notes" / "todo.md").read_text() == "- read\n"


@DB
def test_an_update_replaces_the_files_text(lab):
    # Arrange
    from scitex_hub.project import file_update

    _project, root = lab

    # Act
    file_update(HANDLE, "README.md", "# lab, revised\n")

    # Assert
    assert (root / "README.md").read_text() == "# lab, revised\n"


@DB
def test_a_move_takes_the_file_to_its_new_path(lab):
    # Arrange
    from scitex_hub.project import file_move

    _project, root = lab

    # Act
    file_move(HANDLE, "data/raw.csv", "data/old.csv")

    # Assert
    assert (
        (root / "data" / "raw.csv").exists(),
        (root / "data" / "old.csv").exists(),
    ) == (False, True)


@DB
def test_a_copied_folder_keeps_the_original_too(lab):
    # Arrange
    from scitex_hub.project import file_copy

    _project, root = lab

    # Act
    file_copy(HANDLE, "data", "backup")

    # Assert
    assert [
        (root / folder / "raw.csv").read_text() for folder in ("data", "backup")
    ] == ["a,b\n1,2\n", "a,b\n1,2\n"]


@DB
def test_get_returns_the_files_metadata(lab):
    # Arrange
    from scitex_hub.project import file_get

    # Act
    meta = file_get(HANDLE, "data/raw.csv")

    # Assert
    assert (meta["path"], meta["kind"], meta["size_bytes"]) == ("data/raw.csv", "file", 8)


@DB
def test_a_reader_is_refused_a_new_file(as_reader):
    # Arrange
    from scitex_hub.project import file_create

    # Act
    status = _refusal_status(file_create, HANDLE, "intruder.txt", content="x")

    # Assert
    assert status == 403


@DB
def test_a_readers_refused_file_is_not_written(as_reader):
    # Arrange
    from scitex_hub.project import file_create

    # Act
    _refusal_status(file_create, HANDLE, "intruder.txt", content="x")

    # Assert
    assert not (as_reader / "intruder.txt").exists()


@DB
def test_the_cli_lists_files_as_json(lab):
    # Arrange
    args = ("files", "list", HANDLE, "data", "--json")

    # Act
    result = _cli(*args)

    # Assert
    assert [f["path"] for f in json.loads(result.output)["files"]] == ["data/raw.csv"]


@DB
def test_the_cli_creates_a_folder(lab):
    # Arrange
    _project, root = lab

    # Act
    _cli("files", "create", HANDLE, "figures", "--directory", "--yes")

    # Assert
    assert (root / "figures").is_dir()


@DB
def test_the_cli_update_reads_a_local_file(lab, tmp_path):
    # Arrange
    _project, root = lab
    local = tmp_path / "readme-draft.md"
    local.write_text("# from disk\n")

    # Act
    _cli("files", "update", HANDLE, "README.md", "--from-file", str(local), "--yes")

    # Assert
    assert (root / "README.md").read_text() == "# from disk\n"


@DB
def test_the_cli_will_not_delete_without_yes_when_not_at_a_terminal(lab):
    # Arrange
    _project, root = lab

    # Act
    result = _cli("files", "delete", HANDLE, "README.md")

    # Assert
    assert (result.exit_code, (root / "README.md").exists()) == (2, True)


@DB
def test_the_cli_deletes_a_folder_with_yes(lab):
    # Arrange
    _project, root = lab

    # Act
    _cli("files", "delete", HANDLE, "data", "--yes")

    # Assert
    assert not (root / "data").exists()


@DB
def test_a_dry_run_move_changes_nothing(lab):
    # Arrange
    _project, root = lab

    # Act
    _cli("files", "move", HANDLE, "README.md", "INTRO.md", "--dry-run")

    # Assert
    assert ((root / "README.md").exists(), (root / "INTRO.md").exists()) == (
        True,
        False,
    )


@DB
def test_the_cli_grades_a_folder(lab):
    # Arrange
    from scitex_hub.project import file_get

    owner = User.objects.get(username=HANDLE.split("/")[0])

    # Act: a grade needs a key with full rights (hub_api._full_rights).
    with _signed_in(os.environ["SCITEX_HUB_URL"], owner, ["*"]):
        _cli("files", "grade", HANDLE, "data", "confidential", "--yes")

    # Assert
    assert file_get(HANDLE, "data/raw.csv")["grade"] == "confidential"
