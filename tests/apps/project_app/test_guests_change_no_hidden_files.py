"""Hidden files are for members: a guest who edits changes none, however it is done."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.infra.project_app.models import ProjectMembership
from apps.infra.project_app.services import guest_access
from apps.infra.project_app.services.guest_writing import refuses

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_files_in_and_out import Place  # noqa: E402
from test_guest_access import _client_for, _user  # noqa: E402

PAPER = ".scitex/writer/01_manuscript/contents"
OPEN = [
    "notes.txt",
    "data/more/deep.csv",
    f"{PAPER}/results.tex",
    f"{PAPER}/figures/caption_and_media/01_leaf.PNG",
    f"{PAPER}/tables/caption_and_media/01_ages.csv",
    ".scitex/writer/00_shared/title.tex",
    ".scitex/writer/00_shared/bib_files/mine.bib",
]
CLOSED = [
    ".github/workflows/run.yml",
    ".claude/settings.json",
    ".envrc",
    "data/.hooks/run.sh",
    "data/../.github/run.yml",
    ".scitex/live-paper/reviews/README.md",
    ".scitex/grades.yaml",
    ".scitex/writer/compile.sh",
    ".scitex/writer/config/config_manuscript.yaml",
    ".scitex/writer/scripts/python/run.py",
    ".scitex/writer/01_manuscript/base.tex",
    ".scitex/writer/00_shared/latex_styles/packages.tex",
    f"{PAPER}/latex_styles/packages.tex",
    f"{PAPER}/run.sh",
    f"{PAPER}/.latexmkrc",
    ".scitex/writer/01_manuscript",
    ".",
]


@pytest.fixture
def place(db):
    place = Place("private")
    yield place
    place.end()


@pytest.fixture
def guest(place):
    guest = _user(f"g-{place.owner.username}", guest=True)
    invite, _token = guest_access.create_invite(
        place.project, place.owner, role="editor", access_days=30
    )
    guest_access.accept_invite(invite, guest)
    return guest


@pytest.mark.parametrize(
    "path, refused", [(p, False) for p in OPEN] + [(p, True) for p in CLOSED]
)
def test_what_is_open_to_a_guest(place, guest, path, refused):
    # Arrange
    root = place.root
    # Act
    answer = refuses(guest, root, path)
    # Assert
    assert answer is refused


@pytest.mark.parametrize("path", CLOSED[:-1])
def test_members_with_an_account_are_not_asked(place, path):
    # Arrange
    member = _user(f"m-{place.owner.username}")
    # Act
    answers = [refuses(who, place.root, path) for who in (place.owner, member)]
    # Assert
    assert answers == [False, False]


def test_a_visible_link_to_a_hidden_file_is_a_hidden_file(place, guest):
    # Arrange
    (place.root / ".github").mkdir()
    (place.root / ".github/run.yml").write_text("on: push")
    (place.root / "seen.yml").symlink_to(".github/run.yml")
    # Act
    answer = refuses(guest, place.root, "seen.yml")
    # Assert
    assert answer is True


@pytest.mark.parametrize("name, refused", [(".hooks", True), (".gitkeep", False)])
def test_a_folder_counts_with_what_is_in_it(place, guest, name, refused):
    # Arrange
    (place.root / "data" / name).write_text("")
    # Act
    answer = refuses(guest, place.root, "data")
    # Assert
    assert answer is refused


def _json(client, place, action, **fields):
    return client.post(
        f"/{place.owner.username}/p/api/{action}/",
        json.dumps(fields),
        content_type="application/json",
    )


def _upload(client, place, path):
    file = SimpleUploadedFile(path.rsplit("/", 1)[-1], b"mine")
    address = f"/{place.owner.username}/p/api/files/upload/"
    fields = {"file": file, "path": path, "on_conflict": "replace"}
    return client.post(address, fields)


def _save(client, place, path):
    body = {"project_id": place.project.pk, "path": path, "content": "mine"}
    return client.post(
        "/api/workspace/save-file/", json.dumps(body), content_type="application/json"
    )


def _page(client, place, page, **fields):
    return client.post(f"/{place.owner.username}/p/{page}/", fields)


HIDDEN = ".github/run.yml"
WAYS = {
    "save": lambda c, p: _save(c, p, HIDDEN),
    "save new": lambda c, p: _save(c, p, ".github/new.yml"),
    "upload": lambda c, p: _upload(c, p, ".github/new.yml"),
    "replace": lambda c, p: _upload(c, p, HIDDEN),
    "create": lambda c, p: _json(c, p, "files/create", path=".github/new.yml"),
    "delete": lambda c, p: _json(c, p, "files/delete", path=HIDDEN),
    "delete folder": lambda c, p: _json(c, p, "files/delete", path=".github"),
    "rename": lambda c, p: _json(
        c, p, "files/rename", old_path=HIDDEN, new_name="new.yml"
    ),
    "rename to hidden": lambda c, p: _json(
        c, p, "files/rename", old_path="README.md", new_name=".envrc"
    ),
    "move in": lambda c, p: _json(
        c, p, "files/move", source_path="README.md", dest_path=".github/README.md"
    ),
    "move out": lambda c, p: _json(
        c, p, "files/move", source_path=HIDDEN, dest_path="run.yml"
    ),
    "copy in": lambda c, p: _json(
        c, p, "files/copy", source_path="README.md", dest_path=".github/README.md"
    ),
    "discard": lambda c, p: _json(c, p, "git/discard", paths=[HIDDEN]),
    "discard all": lambda c, p: _json(c, p, "git/discard", paths=["*"]),
    "new file page": lambda c, p: _page(
        c, p, "new-file", directory=".github", file_name="new.yml", content="mine"
    ),
    "upload page": lambda c, p: _page(
        c,
        p,
        "upload",
        directory=".github",
        files=SimpleUploadedFile("new.yml", b"mine"),
    ),
}


def _files(root):
    return {
        path.relative_to(root).as_posix(): path.read_text()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


@pytest.fixture
def changed(place):
    """A hidden file of the owner, changed since the last version."""
    (place.root / ".github").mkdir()
    (place.root / HIDDEN).write_text("first")
    who = ["-c", "user.name=Ann", "-c", "user.email=ann@example.org"]
    for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "one"]):
        subprocess.run(
            ["git", *who, "-c", "core.hooksPath=/dev/null", *step],
            cwd=place.root,
            check=True,
            capture_output=True,
        )
    (place.root / HIDDEN).write_text("the owner's change")
    return place


@pytest.mark.parametrize("way", WAYS)
def test_no_way_of_writing_reaches_a_hidden_file(changed, guest, way):
    # Arrange
    before = _files(changed.root)
    client = _client_for(guest)
    # Act
    WAYS[way](client, changed)
    # Assert
    assert _files(changed.root) == before


@pytest.mark.parametrize("way", ["save", "replace", "delete", "move out"])
def test_a_collaborator_changes_them_as_before(changed, way):
    # Arrange
    member = _user(f"c-{changed.owner.username}")
    ProjectMembership.objects.create(
        project=changed.project,
        user=member,
        role="collaborator",
        permission_level="write",
    )
    before = _files(changed.root)
    # Act
    WAYS[way](_client_for(member), changed)
    # Assert
    assert _files(changed.root) != before


@pytest.mark.parametrize("way", [_save, _upload])
def test_a_guest_corrects_the_text_of_the_paper(place, guest, way):
    # Arrange
    text = place.root / PAPER / "results.tex"
    text.parent.mkdir(parents=True)
    text.write_text("Leaves grew.")
    # Act
    way(_client_for(guest), place, f"{PAPER}/results.tex")
    # Assert
    assert text.read_text() == "mine"


def test_the_refusal_says_what_is_open(place, guest):
    # Arrange
    client = _client_for(guest)
    # Act
    answer = _save(client, place, HIDDEN)
    # Assert
    assert (answer.status_code, "name starts with a dot" in answer.json()["error"]) == (
        403,
        True,
    )
