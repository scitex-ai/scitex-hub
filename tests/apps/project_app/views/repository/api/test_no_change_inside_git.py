"""No way through the Hub's file API changes ``.git`` or takes from it.

Real projects on disk and real requests through the URLconf.
"""

import json
import subprocess
import zipfile
from urllib.parse import quote

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.project_app.models import Project
from apps.workspace.files_app.services import workspace_fs as fs

pytestmark = [pytest.mark.django_db, pytest.mark.security]

API = "/in-git/lab/api/files"
GIT_NAMES = [".git/hooks/post-commit", "a/.GIT/x", "git~1/x", ".git. /x", "in-git/x"]
#: What is there, by its name and through a link.
THERE = [".git", ".git/HEAD", "in-git", "in-git/HEAD"]


@pytest.fixture
def lab(tmp_path):
    owner = User.objects.create_user("in-git", "in-git@example.org", password="x")
    with override_settings(BASE_DIR=tmp_path):
        project = Project.objects.create(name="lab", slug="lab", owner=owner)
        project.get_local_path().mkdir(parents=True, exist_ok=True)
        yield project


@pytest.fixture
def client(lab):
    client = Client()
    client.force_login(lab.owner)
    return client


@pytest.fixture
def repository(lab):
    """The project's folder, with a ``.git`` and a link into it."""
    root = lab.get_local_path()
    (root / "S01.pdf").write_bytes(b"scan")
    (root / ".git" / "hooks").mkdir(parents=True, exist_ok=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / "in-git").symlink_to(".git")
    return root


def _tree(root):
    return sorted(
        (str(p.relative_to(root)), p.is_file() and p.read_bytes())
        for p in root.rglob("*")
    )


def _file(name="S01.pdf"):
    return SimpleUploadedFile(name, b"x")


def _json(client, url, body):
    return client.post(url, json.dumps(body), content_type="application/json")


def _text(client, name, lab, path):
    body = {"project_id": lab.pk, "path": path, "content": "x"}
    return _json(client, reverse(name), body)


#: Each way that takes a target path: name -> (client, project, path) -> answer.
WAYS = {
    "upload": lambda c, lab, p: c.post(f"{API}/upload/", {"file": _file(), "path": p}),
    "upload, replacing": lambda c, lab, p: c.post(
        f"{API}/upload/", {"file": _file(), "path": p, "on_conflict": "replace"}
    ),
    "check of names": lambda c, lab, p: c.post(
        f"{API}/upload/", {"check_only": "1", "path": p}
    ),
    "create": lambda c, lab, p: _json(c, f"{API}/create/", {"path": p}),
    "create folder": lambda c, lab, p: _json(
        c, f"{API}/create/", {"path": p, "type": "directory"}
    ),
    "move": lambda c, lab, p: _json(
        c, f"{API}/move/", {"source_path": "S01.pdf", "dest_path": p}
    ),
    "copy": lambda c, lab, p: _json(
        c, f"{API}/copy/", {"source_path": "S01.pdf", "dest_path": p}
    ),
    "link": lambda c, lab, p: _json(
        c, f"{API}/symlink/", {"source": "S01.pdf", "target": p}
    ),
    "upload page": lambda c, lab, p: c.post(
        "/in-git/lab/upload/", {"directory": p.rpartition("/")[0], "files": _file("x")}
    ),
    "new file page": lambda c, lab, p: c.post(
        "/in-git/lab/new-file/", {"file_name": p, "content": "x"}
    ),
    "editor save": lambda c, lab, p: _text(c, "workspace_api:save_file", lab, p),
    "console create": lambda c, lab, p: _text(c, "console_app:api_create_file", lab, p),
    "console save": lambda c, lab, p: _text(c, "console_app:api_save_file", lab, p),
    "developer app": lambda c, lab, p: _json(
        c,
        "/apps/store/dev/in-git/an-app/project/lab/files/write/",
        {"path": p, "content": "x"},
    ),
    "delete": lambda c, lab, p: _json(c, f"{API}/delete/", {"path": p}),
    "console delete": lambda c, lab, p: _text(c, "console_app:api_delete_file", lab, p),
    "developer app delete": lambda c, lab, p: c.delete(
        f"/apps/store/dev/in-git/an-app/project/lab/files/delete/?path={quote(p)}"
    ),
}


@pytest.mark.parametrize("way", WAYS)
def test_nothing_is_written_into_the_git_folder(lab, client, repository, way):
    # Arrange
    before = _tree(repository)
    # Act
    answers = {path: WAYS[way](client, lab, path).status_code for path in GIT_NAMES}
    # Assert
    assert (answers, _tree(repository)) == (dict.fromkeys(GIT_NAMES, 400), before)


@pytest.mark.parametrize(
    ("action", "body"),
    [
        ("rename", {"old_path": "S01.pdf", "new_name": ".git"}),
        ("rename", {"old_path": "S01.pdf", "new_name": "GIT~1"}),
        ("rename", {"old_path": ".git", "new_name": "old"}),
        ("rename", {"old_path": ".git/HEAD", "new_name": "x"}),
        ("move", {"source_path": ".git/HEAD", "dest_path": "head"}),
        ("move", {"source_path": ".git", "dest_path": "old"}),
        ("copy", {"source_path": ".git/HEAD", "dest_path": "head"}),
        ("copy", {"source_path": "in-git/HEAD", "dest_path": "head"}),
        ("symlink", {"source": ".git/HEAD", "target": "head"}),
    ],
)
def test_nothing_is_renamed_or_taken_out(client, repository, action, body):
    # Arrange
    before = _tree(repository)
    # Act
    answer = _json(client, f"{API}/{action}/", body)
    # Assert
    assert (answer.status_code, _tree(repository)) == (400, before)


def _bundle(client, root, member, output):
    with zipfile.ZipFile(root / "a.figz", "w") as bundle:
        bundle.writestr(member, "x")
    before = _tree(root)
    answer = _json(
        client,
        f"{API}/extract-bundle/",
        {"bundle_path": "a.figz", "output_path": output},
    )
    return answer.status_code, _tree(root) == before


@pytest.mark.parametrize(
    ("member", "output"), [(".git/hooks/x", "out"), ("x", ".git/out")]
)
def test_a_bundle_does_not_bring_a_git_folder(client, repository, member, output):
    # Arrange
    expected = (400, True)
    # Act
    result = _bundle(client, repository, member, output)
    # Assert
    assert result == expected


def test_a_harmless_bundle_is_still_extracted(client, repository):
    # Arrange
    member = "in/x.txt"
    # Act
    _bundle(client, repository, member, "out")
    # Assert
    assert (repository / "out/in/x.txt").read_text() == "x"


def test_gitignore_and_github_are_ordinary_names(client, repository):
    # Arrange
    ci = {"file": _file("ci.yml"), "path": ".github/workflows/"}
    ignore = {"source_path": ".gitignore", "dest_path": "sub/.gitignore"}
    # Act
    answers = [
        _json(client, f"{API}/create/", {"path": ".gitignore"}).status_code,
        _json(client, f"{API}/copy/", ignore).status_code,
        client.post(f"{API}/upload/", ci).status_code,
    ]
    # Assert
    assert answers == [200, 200, 200]


# -- the Files app -------------------------------------------------------------


def _home(tmp_path, project="paper"):
    root = tmp_path / "alice"
    folder = root / "proj" / project
    (folder / ".git").mkdir(parents=True)
    (folder / "in-git").symlink_to(".git")
    (folder / "a.txt").write_text("a")
    return root


FILES_APP = {
    "rename": lambda root: fs.rename(root, "proj/paper/a.txt", "git~1"),
    "new folder": lambda root: fs.make_dir(root, "proj/paper", "GIT~1"),
    "new folder by a link": lambda root: fs.make_dir(root, "proj/paper/in-git", "x"),
    "move": lambda root: fs.move(root, "proj/paper/a.txt", "proj/paper/in-git"),
    "upload": lambda root: fs.save_upload(root, "proj/paper/in-git", _file("config")),
}


@pytest.mark.parametrize("way", FILES_APP)
def test_the_files_app_does_not_change_the_git_folder(tmp_path, way):
    # Arrange
    root = _home(tmp_path)
    before = _tree(root)
    # Act
    try:
        FILES_APP[way](root)
        refused = False
    except fs.WorkspacePathError:
        refused = True
    # Assert
    assert (refused, _tree(root)) == (True, before)


def test_a_project_named_like_a_version_control_folder_works(tmp_path):
    # Arrange
    root = _home(tmp_path, project="cvs")
    # Act
    fs.rename(root, "proj/cvs/a.txt", "b.txt")
    # Assert
    assert (root / "proj/cvs/b.txt").exists()


# -- deleting and reading what is there ----------------------------------------


@pytest.mark.parametrize("way", ["delete", "console delete", "developer app delete"])
def test_the_git_folder_is_not_deleted(lab, client, repository, way):
    # Arrange
    before = _tree(repository)
    # Act
    answers = [WAYS[way](client, lab, path).status_code for path in THERE]
    # Assert
    assert (answers, _tree(repository)) == ([400] * 4, before)


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def real_repository(repository):
    _git(repository, "init", "-q")
    _git(repository, "config", "user.email", "a@example.org")
    _git(repository, "config", "user.name", "a")
    return repository


def test_discarding_changes_does_not_delete_the_git_folder(client, real_repository):
    # Arrange
    (real_repository / "new.txt").write_text("x")
    body = {"paths": [".git", ".git/HEAD", "new.txt"]}
    # Act
    data = _json(client, "/in-git/lab/api/git/discard/", body).json()
    # Assert
    assert (
        data["discarded"],
        (real_repository / ".git" / "HEAD").exists(),
        (real_repository / "new.txt").exists(),
    ) == (["new.txt"], True, False)


def test_staging_and_committing_still_work(client, real_repository):
    # Arrange
    git = "/in-git/lab/api/git"
    # Act
    answers = [
        _json(client, f"{git}/stage/", {"paths": ["S01.pdf"]}).json()["success"],
        _json(client, f"{git}/commit/", {"message": "one"}).json()["success"],
    ]
    # Assert
    assert answers == [True, True]


def test_a_folder_that_holds_a_repository_can_be_deleted(client, repository):
    # Arrange
    (repository / "clone" / ".git").mkdir(parents=True)
    # Act
    answer = _json(client, f"{API}/delete/", {"path": "clone"})
    # Assert
    assert (answer.status_code, (repository / "clone").exists()) == (200, False)


HUB = "/apps/my-projects/api"
DEV = "/apps/store/dev/in-git/an-app/project/lab/files"
READING = {
    "file viewer": "/in-git/lab/blob/{}?mode=raw",
    "folder page": "/in-git/lab/{}/",
    "project pane, file": HUB + "/file/?path={}",
    "project pane, folder": HUB + "/browse/?path={}",
    "concatenate": "/in-git/lab/api/concatenate/{}",
    "developer app, file": DEV + "/?path={}",
    "developer app, folder": DEV + "/list/?path={}",
}


@pytest.mark.parametrize("way", READING)
def test_nothing_is_read_out_of_the_git_folder(client, repository, way):
    # Arrange
    session = client.session
    session["current_project_slug"] = "lab"
    session.save()
    # Act
    answers = [client.get(READING[way].format(p)).status_code for p in THERE]
    # Assert
    assert answers == [404] * 4


@pytest.mark.parametrize(
    ("way", "path"),
    [
        ("file viewer", "notes/a.md"),
        ("folder page", "notes"),
        ("project pane, file", "notes/a.md"),
        ("project pane, folder", "notes"),
        ("concatenate", "notes"),
        ("developer app, file", "notes/a.md"),
        ("developer app, folder", "notes"),
    ],
)
def test_ordinary_files_are_still_read(client, repository, way, path):
    # Arrange
    (repository / "notes").mkdir()
    (repository / "notes" / "a.md").write_text("hello")
    # Act
    answer = client.get(READING[way].format(path))
    # Assert
    assert answer.status_code == 200


def test_concatenating_the_project_leaves_the_git_folder_out(client, repository):
    # Arrange
    (repository / ".git" / "hooks" / "note.md").write_text("inside git")
    (repository / "a.md").write_text("ordinary")
    # Act
    content = client.get("/in-git/lab/api/concatenate/").json()["content"]
    # Assert
    assert ("ordinary" in content, "inside git" in content) == (True, False)
