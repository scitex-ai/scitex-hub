"""A project's page shows its paper, and a guest who edits can save."""

from __future__ import annotations

import json
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.infra.project_app.services import guest_access
from apps.infra.project_app.services.member_roles import GUEST_ROLES
from apps.infra.project_app.services.project_paper import paper_of

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_files_in_and_out import Place  # noqa: E402
from test_guest_access import _user  # noqa: E402

WRITER = ".scitex/writer"
PDF = f"{WRITER}/01_manuscript/manuscript.pdf"
TEXT = f"{WRITER}/01_manuscript/contents/results.tex"


@pytest.fixture
def place(db):
    place = Place("private")
    yield place
    place.end()


def _write(place, name, text, at):
    path = place.root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, (at, at))


def _title(place, words):
    command = r"\newcommand{\scitexmanuscripttitle}{%"
    _write(
        place,
        f"{WRITER}/00_shared/title.tex",
        f"%% not \\title{{this}}\n{command}\n{words}\n}}\n",
        1_000,
    )


@pytest.fixture
def paper(place):
    _title(place, r"Basil \& \emph{shade}\\ in {June}")
    _write(place, TEXT, "Leaves grew.", 2_000)
    _write(place, PDF, "%PDF-1.4", 3_000)
    return place


def _page(place, who, query=""):
    client = place.person(who)
    return client.get(f"/{place.owner.username}/p/{query}").content.decode()


@pytest.mark.parametrize("query", ["", "?view=repository"])
def test_the_owner_sees_title_pdf_and_the_way_into_writer(paper, query):
    # Arrange
    name = paper.owner.username
    wanted = [
        "Basil &amp; shade in June",
        f'href="/{name}/p/blob/{PDF}"',
        f'data-write-a-paper href="/apps/writer/?project={name}/p"',
    ]
    # Act
    page = _page(paper, "owner", query)
    # Assert
    assert [part in page for part in wanted] == [True, True, True]


def test_a_guest_sees_the_paper_and_no_way_into_writer(paper):
    # Arrange
    parts = ["data-project-paper", "data-paper-pdf", "data-write-a-paper"]
    # Act
    page = _page(paper, "guest")
    # Assert
    assert [part in page for part in parts] == [True, True, False]


@pytest.mark.parametrize("written, older", [(2_500, False), (3_500, True)])
def test_a_pdf_older_than_the_text_is_said_to_be_so(paper, written, older):
    # Arrange
    _write(paper, TEXT, "Leaves grew longer.", written)
    # Act
    page = _page(paper, "owner")
    # Assert
    assert ("data-paper-older" in page) is older


def test_a_new_project_has_no_paper_yet(place):
    # Arrange
    _title(place, "Your Manuscript Title Here")
    # Act
    page = _page(place, "owner")
    # Assert
    assert ("data-project-paper" in page, "data-write-a-paper" in page) == (False, True)


def test_a_paper_without_a_pdf_is_shown_with_its_title(place):
    # Arrange
    _title(place, "Basil")
    # Act
    found = paper_of(place.project, place.owner)
    # Assert
    assert (found["title"], found["pdf"], found["older"]) == ("Basil", "", False)


def test_a_visitor_is_led_to_no_file_that_is_not_published(db):
    # Arrange
    place = Place("public")
    _title(place, "Basil")
    _write(place, PDF, "%PDF-1.4", 3_000)
    # Act
    try:
        page = _page(place, "visitor")
    finally:
        place.end()
    # Assert
    assert ("scitex-tree-" in page, "data-project-paper" in page) == (True, False)


def test_a_pdf_outside_the_project_is_not_the_projects(place, tmp_path):
    # Arrange
    (tmp_path / "other.pdf").write_text("%PDF-1.4")
    link = place.root / PDF
    link.parent.mkdir(parents=True)
    link.symlink_to(tmp_path / "other.pdf")
    # Act
    found = paper_of(place.project, place.owner)
    # Assert
    assert found is None


# --- a guest who edits -----------------------------------------------------------


@pytest.fixture
def guest_of(place):
    """A guest account in the project, signed in, by its role."""

    def client_of(role):
        guest = _user(f"g-{role}-{place.owner.username}", guest=True)
        invite, _token = guest_access.create_invite(
            place.project, place.owner, role=role, access_days=30
        )
        guest_access.accept_invite(invite, guest)
        client = place.person("visitor")
        client.force_login(guest)
        return client

    return client_of


def _save(client, project_id, path="README.md"):
    body = {"project_id": project_id, "path": path, "content": "changed"}
    return client.post(
        "/api/workspace/save-file/", json.dumps(body), content_type="application/json"
    )


@pytest.mark.parametrize(
    "role, status, text",
    [
        ("editor", 200, "changed"),
        ("commenter", 403, "# p\n"),
        ("viewer", 403, "# p\n"),
    ],
)
def test_saving_is_open_to_a_guest_who_may_edit(place, guest_of, role, status, text):
    # Arrange
    client = guest_of(role)
    # Act
    answer = _save(client, place.project.pk)
    # Assert
    assert (answer.status_code, (place.root / "README.md").read_text()) == (
        status,
        text,
    )


@pytest.mark.parametrize("project_id", [0, "x", None])
def test_a_guest_saves_nothing_in_another_project(guest_of, project_id):
    # Arrange
    client = guest_of("editor")
    # Act
    answer = _save(client, project_id)
    # Assert
    assert answer.status_code == 403


@pytest.mark.parametrize("whose", ["owner", "stranger"])
def test_a_guest_saves_nothing_in_a_project_it_is_not_invited_to(
    place, guest_of, whose
):
    # Arrange
    client = guest_of("editor")
    other = Place("private")
    if whose == "owner":
        type(other.project).objects.filter(pk=other.project.pk).update(
            owner=place.owner, name="q", slug="q"
        )
    # Act
    try:
        answer = _save(client, other.project.pk)
        text = (other.root / "README.md").read_text()
    finally:
        other.end()
    # Assert
    assert (answer.status_code, text) == (403, "# p\n")


def test_an_invitation_that_has_ended_saves_nothing(place, guest_of):
    # Arrange
    client = guest_of("editor")
    place.project.memberships.update(expires_at=timezone.now() - timedelta(minutes=1))
    # Act
    answer = _save(client, place.project.pk)
    # Assert
    assert (answer.status_code, (place.root / "README.md").read_text()) == (
        403,
        "# p\n",
    )


@pytest.mark.parametrize(
    "path, taken",
    [
        ("notes.txt", True),
        (f"{WRITER}/01_manuscript/contents/results.tex", True),
        (".github/workflows/run.yml", False),
        (".git/hooks/pre-commit", False),
        ("../outside.txt", False),
    ],
)
def test_saving_takes_a_guest_where_the_upload_does(place, guest_of, path, taken):
    # Arrange: the same place, once by an upload and once by the editor.
    client = guest_of("editor")
    folder, name = path.rsplit("/", 1) if "/" in path else ("", path)
    target = place.root / path
    # Act
    client.post(
        f"/{place.owner.username}/p/api/files/upload/",
        {"file": SimpleUploadedFile(name, b"uploaded"), "path": path},
    )
    uploaded = target.is_file()
    target.unlink(missing_ok=True)
    _save(client, place.project.pk, path)
    # Assert
    assert (uploaded, target.is_file()) == (taken, taken), folder


def test_a_guest_account_gets_no_way_into_writer_even_when_it_edits(paper, guest_of):
    # Arrange
    client = guest_of("editor")
    # Act
    page = client.get(f"/{paper.owner.username}/p/").content.decode()
    # Assert
    assert ("data-project-paper" in page, "data-write-a-paper" in page) == (True, False)


def test_the_role_edit_says_what_a_guest_can_change():
    # Arrange
    does = {role["value"]: str(role["does"]) for role in GUEST_ROLES}
    # Act
    words = does["collaborator"]
    # Assert
    assert ("LaTeX file" in words, "not open to a guest" in words) == (True, True)


@pytest.mark.parametrize("section", ['id="collaborators"', 'id="guests"'])
def test_the_sharing_page_says_who_is_who_at_both_places(place, section):
    # Arrange
    client = place.person("owner")
    # Act
    page = client.get(f"/{place.owner.username}/p/settings/").content.decode()
    # Assert
    assert "data-who-is-who" in page.split(section, 1)[1][:2_000]


def test_the_time_of_the_pdf_is_shown_in_the_readers_time_zone(paper):
    # Arrange
    parts = ["data-local-time", "public_app/js/local-time"]
    # Act
    page = _page(paper, "owner")
    # Assert
    assert [part in page for part in parts] == [True, True]
