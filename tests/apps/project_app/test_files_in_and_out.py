"""Files come into a project, are changed there, and leave it as a ZIP."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import types
import uuid
import zipfile

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.template.loader import render_to_string
from django.test import Client
from django.utils import translation

from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.services import (
    guest_access,
    project_archive,
)
from apps.infra.project_app.services.filesystem.paths import get_user_base_path
from apps.infra.project_app.views.projects import archive

NAMES = ["README.md", "data/sample.csv"]


class Place:
    """A project with two files, and the people around it."""

    def __init__(self, visibility: str = "private"):
        self.owner = User.objects.create_user(f"io-{uuid.uuid4().hex[:8]}")
        self.root = get_user_base_path(self.owner) / "p"
        (self.root / "data").mkdir(parents=True)
        (self.root / "data/sample.csv").write_text("a,b\n1,2\n")
        (self.root / "README.md").write_text("# p\n")
        self.project = Project(
            name="p", slug="p", owner=self.owner, visibility=visibility
        )
        # No signals: they would make a Git repository of it.
        Project.objects.bulk_create([self.project])

    def person(self, who: str) -> Client:
        client = Client(HTTP_ACCEPT_LANGUAGE="en")
        if who == "owner":
            client.force_login(self.owner)
        elif who != "visitor":
            user = User.objects.create_user(f"{who}-{uuid.uuid4().hex[:8]}")
            if who == "member":
                ProjectMembership.objects.create(
                    project=self.project,
                    user=user,
                    role="collaborator",
                    permission_level="read",
                )
            if who == "guest":
                invite, _token = guest_access.create_invite(
                    self.project, self.owner, role="viewer", access_days=30
                )
                guest_access.accept_invite(invite, user)
            client.force_login(User.objects.get(pk=user.pk))
        return client

    def zip(self, client: Client, *, browser: bool = True, query: str = ""):
        accept = "text/html,*/*" if browser else "*/*"
        address = f"/{self.owner.username}/p/archive.zip{query}"
        return client.get(address, HTTP_ACCEPT=accept)

    def save(self, client: Client, path: str, **sent):
        body = {"project_id": str(self.project.pk), "path": path, **sent}
        return client.post(
            "/api/workspace/save-file/",
            json.dumps(body),
            content_type="application/json",
        )

    def end(self):
        shutil.rmtree(self.root.parent.parent, ignore_errors=True)


@pytest.fixture
def private(db):
    cache.clear()
    place = Place()
    yield place
    place.end()


@pytest.fixture
def public(db):
    cache.clear()
    place = Place("public")
    yield place
    place.end()


def _names(answer) -> list[str]:
    content = b"".join(answer.streaming_content)
    return sorted(zipfile.ZipFile(io.BytesIO(content)).namelist())


# --- the ZIP ---------------------------------------------------------------


@pytest.mark.parametrize("who", ["owner", "member", "guest"])
def test_everybody_who_may_see_a_private_project_gets_the_zip(private, who):
    # Arrange
    client = private.person(who)
    # Act
    names = _names(private.zip(client))
    # Assert
    assert names == NAMES


def test_a_public_project_is_downloaded_without_an_account(public):
    # Arrange
    client = public.person("visitor")
    # Act
    names = _names(public.zip(client))
    # Assert
    assert names == NAMES


def test_a_private_project_sends_a_visitor_to_the_sign_in(private):
    # Arrange
    client = private.person("visitor")
    # Act
    answer = private.zip(client)
    # Assert
    assert answer.status_code == 302 and "login" in answer["Location"]


def test_a_large_project_says_its_size_first(private):
    # Arrange
    with (private.root / "data/large.bin").open("wb") as large:
        large.truncate(archive.LARGE_BYTES + 1)
    # Act
    text = private.zip(private.person("owner")).content.decode()
    # Assert
    assert "This project holds 3 files, 100.0\xa0MB in all." in text


def test_the_page_with_the_size_starts_the_download(private):
    # Arrange
    with (private.root / "data/large.bin").open("wb") as large:
        large.truncate(archive.LARGE_BYTES + 1)
    client = private.person("owner")
    text = private.zip(client).content.decode()
    # Act
    link = re.search(r'href="([^"]+)" data-archive-start', text).group(1)
    answer = client.get(link, HTTP_ACCEPT="text/html")
    # Assert
    assert answer["Content-Type"] == "application/zip"


def test_a_program_gets_a_large_zip_at_once(private):
    # Arrange
    with (private.root / "data/large.bin").open("wb") as large:
        large.truncate(archive.LARGE_BYTES + 1)
    # Act
    answer = private.zip(private.person("owner"), browser=False)
    # Assert
    assert answer["Content-Type"] == "application/zip"


def test_a_project_over_the_limit_says_so_in_one_sentence(public):
    # Arrange
    with (public.root / "data/large.bin").open("wb") as large:
        large.truncate(1024**3 + 1)
    # Act
    answer = public.zip(public.person("visitor"))
    # Assert
    assert (
        answer.status_code == 413
        and "One download may hold at most 1.0\xa0GB" in answer.content.decode()
    )


def test_a_project_without_files_says_so(private):
    # Arrange
    shutil.rmtree(private.root)
    # Act
    answer = private.zip(private.person("owner"))
    # Assert
    assert "has no files on the Hub to download" in answer.content.decode()


def test_a_file_that_goes_away_meanwhile_is_named_in_the_zip(tmp_path):
    # Arrange
    (tmp_path / "a.txt").write_text("a")
    files = [(tmp_path / "a.txt", "a.txt"), (tmp_path / "gone.txt", "gone.txt")]
    content = b"".join(project_archive.stream(files))
    # Act
    note = zipfile.ZipFile(io.BytesIO(content)).read(project_archive.LEFT_OUT)
    # Assert
    assert b"gone.txt" in note


# --- editing ---------------------------------------------------------------


def test_a_text_file_is_saved(private):
    # Arrange
    client = private.person("owner")
    # Act
    private.save(client, "README.md", content="# new\n", opened="# p\n")
    # Assert
    assert (private.root / "README.md").read_text() == "# new\n"


def test_a_file_changed_by_somebody_else_is_not_saved_over(private):
    # Arrange
    client = private.person("owner")
    (private.root / "README.md").write_text("# theirs\n")
    # Act
    answer = private.save(client, "README.md", content="# mine\n", opened="# p\n")
    # Assert
    assert (answer.status_code, (private.root / "README.md").read_text()) == (
        409,
        "# theirs\n",
    )


def test_saving_keeps_the_line_ends_of_the_file(private):
    # Arrange
    client = private.person("owner")
    (private.root / "win.txt").write_bytes(b"\xef\xbb\xbfa\r\nb\r\n")
    # Act
    private.save(client, "win.txt", content="a\nB\n", opened="a\r\nb\r\n")
    # Assert
    assert (private.root / "win.txt").read_bytes() == b"\xef\xbb\xbfa\r\nB\r\n"


def test_a_file_that_is_no_utf8_text_stays_as_it_is(private):
    # Arrange
    client = private.person("owner")
    ages = "年齢,人数\r\n".encode("cp932")
    (private.root / "ages.csv").write_bytes(ages)
    # Act
    private.save(client, "ages.csv", content="x")
    # Assert
    assert (private.root / "ages.csv").read_bytes() == ages


@pytest.mark.parametrize(("who", "shown"), [("owner", True), ("member", False)])
def test_adding_and_saving_are_offered_to_whoever_may_change_it(private, who, shown):
    # Arrange
    client = private.person(who)
    # Act
    page = client.get(f"/{private.owner.username}/p/").content.decode()
    # Assert
    assert [
        mark in page
        for mark in ('data-tree-header-action="add-files"', "data-viewer-save")
    ] == [shown, shown]


@pytest.mark.parametrize("page", ["?view=repository", "data/?view=repository"])
def test_the_repository_screen_adds_files_and_folders(private, page):
    # Arrange
    client = private.person("owner")
    # Act
    text = client.get(f"/{private.owner.username}/p/{page}").content.decode()
    # Assert
    assert [mark in text for mark in ('data-add="files"', 'data-add="folder"')] == [
        True,
        True,
    ]


# --- a paper of one's own ----------------------------------------------------


def test_the_new_project_page_says_that_a_paper_can_be_brought(private):
    # Arrange
    client = private.person("owner")
    # Act
    page = client.get("/new/").content.decode()
    # Assert
    assert 'href="/new/bring/"' in page


def test_bringing_a_paper_makes_a_project_first(private):
    # Arrange
    client = private.person("owner")
    # Act
    answer = client.get("/new/bring/")
    # Assert
    assert answer["Location"] == "/new/?next=%2Fnew%2Fbring%2F"


def test_bringing_a_paper_to_a_project_adds_files_there(private):
    # Arrange
    client = private.person("owner")
    name = private.owner.username
    # Act
    answer = client.get(f"/new/bring/?project={name}/p")
    # Assert
    assert answer["Location"] == f"/{name}/p/upload/"


def test_a_project_one_may_only_read_takes_no_paper(private):
    # Arrange
    client = private.person("member")
    # Act
    answer = client.get(f"/new/bring/?project={private.owner.username}/p")
    # Assert
    assert answer["Location"].startswith("/new/")


@pytest.mark.parametrize("page", ["/new/", "/{owner}/p/upload/"])
def test_what_a_word_file_can_do_is_said_before_it_is_chosen(private, page):
    # Arrange
    client = private.person("owner")
    address = page.format(owner=private.owner.username)
    # Act
    text = client.get(address).content.decode()
    # Assert
    assert ("data-which-files" in text, "Word file" in text) == (True, True)


def test_the_page_where_files_are_chosen_has_a_way_to_writer(private):
    # Arrange
    name = private.owner.username
    # Act
    page = private.person("owner").get(f"/{name}/p/upload/").content.decode()
    # Assert
    assert f'href="/apps/writer/?project={name}/p"' in page


@pytest.mark.parametrize("view", ["", "?view=repository", "data/?view=repository"])
@pytest.mark.parametrize("who, said", [("owner", True), ("member", False)])
def test_the_projects_page_says_that_one_can_write_a_paper(private, view, who, said):
    # Arrange
    client = private.person(who)
    # Act
    page = client.get(f"/{private.owner.username}/p/{view}").content.decode()
    # Assert
    assert ("data-write-a-paper" in page) is said


class _Writer:
    """A module in the place of the installed Writer's import."""

    def __init__(self, **names):
        self.module = types.ModuleType("scitex_writer.migration")
        vars(self.module).update(names)

    def __enter__(self):
        self.before = sys.modules.get(self.module.__name__)
        sys.modules[self.module.__name__] = self.module

    def __exit__(self, *_):
        sys.modules.pop(self.module.__name__)
        if self.before is not None:
            sys.modules[self.module.__name__] = self.before


@pytest.mark.parametrize(
    "names, words",
    [
        ({}, ["Word files cannot be read in yet", "LaTeX files and a ZIP cannot"]),
        (
            {"PAPER_SUFFIXES": (".zip",)},
            ["Word files cannot be read in yet", "from a ZIP file"],
        ),
        (
            {"PAPER_SUFFIXES": (".zip", ".docx")},
            ["Writer can take over a Word file", "from a ZIP file"],
        ),
    ],
)
def test_the_sentence_follows_the_installed_writer(names, words):
    # Arrange
    name = "project_app/projects/create_partials/which_files_become_a_paper.html"
    # Act
    with _Writer(**names), translation.override("en"):
        text = render_to_string(name)
    # Assert
    assert [word in text for word in words] == [True, True]


def test_the_import_is_offered_as_soon_as_writer_has_it(private):
    # Arrange
    client = private.person("owner")
    # Act
    with _Writer(PAPER_SUFFIXES=(".docx",)):
        page = client.get(f"/{private.owner.username}/p/upload/").content.decode()
    # Assert
    assert "Take over this manuscript" in page


# --- keeping a version -----------------------------------------------------------


@pytest.mark.parametrize(
    "message, words",
    [("", "Write a commit message first."), ("mine", "No changes are staged.")],
)
def test_what_is_missing_for_a_version_is_said(private, message, words):
    # Arrange
    folder = private.root
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True, capture_output=True)
    # Act
    answer = private.person("owner").post(
        f"/{private.owner.username}/p/api/git/commit/",
        json.dumps({"message": message}),
        content_type="application/json",
    )
    # Assert
    assert (answer.status_code, words in answer.json()["error"]) == (400, True)


# --- the address of a file without "blob" --------------------------------------


@pytest.mark.parametrize("who", ["owner", "member", "guest"])
@pytest.mark.parametrize("end", ["", "/"])
def test_a_files_plain_address_leads_to_the_file(private, who, end):
    # Arrange
    start = f"/{private.owner.username}/p"
    # Act
    answer = private.person(who).get(f"{start}/data/sample.csv{end}", follow=True)
    # Assert
    assert (answer.status_code, answer.redirect_chain[-1][0]) == (
        200,
        f"{start}/blob/data/sample.csv",
    )


def test_a_visitor_reads_a_file_of_a_public_project_at_its_plain_address(public):
    # Arrange
    start = f"/{public.owner.username}/p"
    # Act
    answer = public.person("visitor").get(f"{start}/data/sample.csv/")
    # Assert
    assert answer["Location"] == f"{start}/blob/data/sample.csv"


@pytest.mark.parametrize(
    "name", ["data/none.csv/", "data/sample.csv/more/", ".git/config/"]
)
def test_what_is_not_there_is_not_found(private, name):
    # Arrange
    (private.root / ".git").mkdir()
    (private.root / ".git/config").write_text("[core]")
    # Act
    answer = private.person("owner").get(f"/{private.owner.username}/p/{name}")
    # Assert
    assert answer.status_code == 404


def test_somebody_else_does_not_reach_a_private_file_that_way(private):
    # Arrange
    address = f"/{private.owner.username}/p/data/sample.csv/"
    # Act
    answer = private.person("stranger").get(address)
    # Assert
    assert "blob" not in answer.get("Location", "")
