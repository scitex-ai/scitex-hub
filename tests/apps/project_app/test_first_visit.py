"""What somebody without an account meets on a public project's pages.

Once with a project that is only files, as the public example is, and once with
one that has a Git history.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import uuid

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.filesystem.paths import get_user_base_path

GIT = ["git", "-c", "user.name=Ada", "-c", "user.email=ada@example.org"]


class Visit:
    """A public project of files under the Hub's own checkout, and a visitor."""

    def __init__(self, git: bool):
        self.owner = User.objects.create_user(f"fv-{uuid.uuid4().hex[:8]}")
        self.root = get_user_base_path(self.owner) / "p"
        (self.root / "data").mkdir(parents=True)
        (self.root / "data/sample.csv").write_text("a,b\n1,2\n")
        # The Hub has a README too: a Git command that climbs out finds that one.
        (self.root / "README.md").write_text("# p\n")
        if git:
            for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "first"]):
                subprocess.run([*GIT, "-C", str(self.root), *args], check=True)
        self.project = Project(
            name="p", slug="p", owner=self.owner, visibility="public"
        )
        # No signals: they would make a Git repository of it.
        Project.objects.bulk_create([self.project])

    def get(self, page: str):
        return Client(HTTP_ACCEPT_LANGUAGE="en").get(f"/{self.owner.username}/p/{page}")

    def text(self, page: str) -> str:
        return self.get(page).content.decode()

    def end(self):
        shutil.rmtree(self.root.parent.parent, ignore_errors=True)


@pytest.fixture
def files_only(db):
    visit = Visit(git=False)
    yield visit
    visit.end()


@pytest.fixture
def with_git(db):
    visit = Visit(git=True)
    yield visit
    visit.end()


HISTORY = "commits/main/data/sample.csv"
FILE = "blob/data/sample.csv?view=repository"
PAGES = (HISTORY, "commits/main/README.md", FILE, "data/", "?view=repository")


@pytest.mark.parametrize("page", [HISTORY, "commits/main/README.md"])
def test_files_without_a_history_say_so(files_only, page):
    # Arrange
    words = "This project is a set of files without a Git history"
    # Act
    text = files_only.text(page)
    # Assert
    assert words in text


def test_a_history_shows_its_commits(with_git):
    # Arrange
    page = HISTORY
    # Act
    text = with_git.text(page)
    # Assert
    assert "first" in text and "1 commit on main branch" in text


@pytest.mark.parametrize("path", PAGES)
def test_no_page_prints_template_code(files_only, with_git, path):
    # Arrange
    visits = (files_only, with_git)
    # Act
    texts = [visit.text(path) for visit in visits]
    # Assert
    assert [re.findall(r"\{%.{0,40}|\{\{.{0,40}", text) for text in texts] == [[], []]


def test_no_link_of_the_path_leads_to_none(with_git):
    # Arrange
    page = FILE
    # Act
    links = re.findall(r'href="([^"]*)"', with_git.text(page))
    # Assert
    assert [link for link in links if link.split("/")[-1] == "None"] == []


@pytest.mark.parametrize("word", ["?mode=blame", "/commits/"])
def test_history_and_blame_are_offered_where_there_is_one(files_only, with_git, word):
    # Arrange
    page = FILE
    # Act
    offered = (word in files_only.text(page), word in with_git.text(page))
    # Assert
    assert offered == (False, True)


def test_blame_names_who_wrote_a_line(with_git):
    # Arrange
    page = "blob/data/sample.csv?mode=blame"
    # Act
    text = with_git.text(page)
    # Assert
    assert '<div class="blame-author">Ada</div>' in text


@pytest.mark.parametrize(
    ("page", "shown"),
    [
        ("blob/-n?mode=blame", '<div class="blame-author">Ada</div>'),
        ("commits/main/-n", "1 commit on main branch"),
    ],
)
def test_a_file_name_may_begin_with_a_dash(with_git, page, shown):
    # Arrange
    (with_git.root / "-n").write_text("x\n")
    for args in (["add", "--", "-n"], ["commit", "-qm", "dash"]):
        subprocess.run([*GIT, "-C", str(with_git.root), *args], check=True)
    # Act
    text = with_git.text(page)
    # Assert
    assert shown in text


def test_blame_without_a_history_goes_back_to_the_file(files_only):
    # Arrange
    page = "blob/data/sample.csv?mode=blame"
    # Act
    answer = files_only.get(page)
    # Assert
    assert (answer.status_code, answer["Location"].split("/p/")[1]) == (
        302,
        "blob/data/sample.csv",
    )


@pytest.mark.parametrize("page", ["data/", "issues/"])
def test_no_clone_address_stands_empty(files_only, page):
    # Arrange
    fields = r'class="clone-url-input"\s+value=""'
    # Act
    text = files_only.text(page)
    # Assert
    assert not re.search(fields, text)


def test_files_without_a_repository_are_not_offered_to_clone(files_only):
    # Arrange
    page = "data/"
    # Act
    text = files_only.text(page)
    # Assert
    assert "This project has no Git repository to clone." in text


@pytest.mark.parametrize("page", ["data/", "issues/"])
def test_a_repository_shows_its_address_on_every_page(with_git, page):
    # Arrange
    Project.objects.filter(pk=with_git.project.pk).update(gitea_enabled=True)
    # Act
    text = with_git.text(page)
    # Assert
    assert f'/{with_git.owner.username}/p.git"' in text


@pytest.mark.parametrize(
    "nothing", ["WIP", "Overleaf", "/branches/", "/tags/", "new-file/"]
)
def test_the_menus_offer_a_visitor_only_what_works(files_only, nothing):
    # Arrange
    page = "data/"
    # Act
    text = files_only.text(page)
    # Assert
    assert nothing not in text


def test_the_zip_is_offered(files_only):
    # Arrange
    link = f'href="/{files_only.owner.username}/p/archive.zip" data-download-zip'
    # Act
    text = files_only.text("data/")
    # Assert
    assert link in text


def test_a_commit_of_the_hub_is_no_commit_of_the_project(files_only):
    # Arrange: the commit of the checkout around it; an unpacked copy has none.
    head = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", "HEAD"],
        cwd=files_only.root,
        capture_output=True,
        text=True,
    )
    commit = head.stdout.strip() or "0" * 40
    # Act
    answer = files_only.get(f"commit/{commit}/")
    # Assert
    assert answer.status_code == 302
