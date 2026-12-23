"""A file with a virus finding goes to the project's members and nobody else.

One public project with real files and a real git repository, scanned by a real
server speaking clamd's protocol. Each place that gives files out is asked over
HTTP, through the Hub's full URLs, as a visitor and as a member.
"""

import io
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client

from apps.infra.hub_api import _export, _transfer
from apps.infra.project_app.models import Project, ProjectMembership, PullRequest
from apps.infra.project_app.services import project_copy
from apps.infra.project_app.services.file_findings import may_give
from apps.infra.project_app.services.file_scan import sweep
from apps.infra.project_app.services.project_archive import LEFT_OUT
from tests.apps.project_app.services._fixtures.clamd import EICAR, FOUND, Clamd

pytestmark = pytest.mark.django_db

BAD = "tool.txt"
#: A part of the test file that no page would hold for another reason.
TRACE = "STANDARD-ANTIVIRUS" + "-TEST-FILE"
PAGE = "/kept-owner/paper/"


def _git(root, *args):
    done = subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


@pytest.fixture
def scanned(settings, tmp_path):
    """The public project after a scan: a clean README, and EICAR in ``BAD``."""
    settings.BASE_DIR = tmp_path
    settings.ALLOWED_HOSTS = ["testserver"]
    cache.clear()
    owner = User.objects.create_user("kept-owner", "o@example.org", "x")
    member = User.objects.create_user("kept-member", "m@example.org", "x")
    stranger = User.objects.create_user("kept-stranger", "s@example.org", "x")
    project = Project.objects.create(
        name="paper", slug="paper", owner=owner, visibility="public"
    )
    ProjectMembership.objects.create(project=project, user=member)
    root = Path(tmp_path) / "data/users/kept-owner/proj/paper"
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "o@example.org")
    _git(root, "config", "user.name", "o")
    (root / "README.md").write_text("# Clean paper\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "one")
    _git(root, "checkout", "-q", "-b", "develop")
    (root / BAD).write_bytes(EICAR + b"\n")
    (root / "notes.txt").write_text("clean notes\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "two")
    (root / "link.txt").symlink_to(BAD)
    clamd = Clamd()
    settings.SCITEX_SECURITY_CLAMD = clamd.address
    sweep()
    clamd.close()
    return SimpleNamespace(
        project=project, root=root, owner=owner, member=member, stranger=stranger
    )


def _as(user):
    client = Client()
    if user is not None:
        client.force_login(user)
    return client


def _body(response) -> bytes:
    if response.streaming:
        return b"".join(response.streaming_content)
    return response.content


def _file_content(scanned, user, path, **query):
    return _as(user).get(
        f"/api/workspace/file-content/{path}",
        {"project_id": scanned.project.pk, **query},
    )


# --- the one question -------------------------------------------------------


@pytest.mark.parametrize(
    "who, path, given",
    [
        ("owner", BAD, True),
        ("member", BAD, True),
        ("stranger", BAD, False),
        ("stranger", "link.txt", False),
        ("stranger", "notes.txt", True),
    ],
)
def test_who_may_have_which_file(scanned, who, path, given):
    # Arrange
    user = getattr(scanned, who)
    # Act
    answer = may_give(user, scanned.project, scanned.root / path)
    # Assert
    assert answer is given


# --- the file viewer's API --------------------------------------------------


@pytest.mark.parametrize(
    "query", [{}, {"raw": "true"}, {"download": "true", "raw": "true"}]
)
@pytest.mark.parametrize("path", [BAD, "link.txt"])
def test_the_viewer_api_keeps_it_from_a_visitor(scanned, path, query):
    # Arrange
    # Act
    response = _file_content(scanned, None, path, **query)
    # Assert
    assert (response.status_code, TRACE.encode() in _body(response)) == (403, False)


def test_changing_the_file_does_not_open_it_for_a_visitor(scanned):
    # Arrange
    (scanned.root / BAD).write_bytes(EICAR + b" changed")
    # Act
    response = _file_content(scanned, None, BAD)
    # Assert
    assert response.status_code == 403


def test_a_link_in_place_of_the_moved_file_does_not_open_it(scanned):
    # Arrange
    (scanned.root / BAD).rename(scanned.root / "moved.txt")
    (scanned.root / BAD).symlink_to("moved.txt")
    # Act
    response = _file_content(scanned, None, "moved.txt")
    # Assert
    assert response.status_code == 403


def test_the_viewer_api_gives_a_visitor_a_clean_file(scanned):
    # Arrange
    # Act
    response = _file_content(scanned, None, "notes.txt")
    # Assert
    assert response.json()["content"] == "clean notes\n"


def test_the_viewer_api_names_the_finding_to_a_member(scanned):
    # Arrange
    # Act
    answer = _file_content(scanned, scanned.member, BAD).json()
    # Assert
    assert (answer["finding"], TRACE in answer["content"]) == (FOUND, True)


# --- the repository pages ---------------------------------------------------


@pytest.mark.parametrize(
    "query", ["mode=raw", "mode=download", "mode=view", "mode=blame", "view=repository"]
)
def test_the_file_page_keeps_it_from_a_visitor(scanned, query):
    # Arrange
    Project.objects.update(git_clone_path=str(scanned.root))
    # Act
    response = _as(None).get(f"{PAGE}blob/{BAD}?{query}")
    # Assert
    assert (response.status_code, TRACE.encode() in _body(response)) == (403, False)


def test_the_file_page_names_the_finding_to_a_member(scanned):
    # Arrange
    # Act
    page = _as(scanned.member).get(f"{PAGE}blob/{BAD}?view=repository")
    # Assert
    assert f"{BAD}: {FOUND}" in page.content.decode()


def test_the_project_page_names_the_finding_to_a_member(scanned):
    # Arrange
    # Act
    page = _as(scanned.member).get(PAGE)
    # Assert
    assert f"{BAD}: {FOUND}" in page.content.decode()


@pytest.fixture
def with_a_large_file(scanned, settings):
    """After a scan that left one file out, because it is over the size limit."""
    settings.SCITEX_HUB_FILE_SCAN_ENABLED = True
    settings.SCITEX_HUB_FILE_SCAN_MAX_MB = 1
    (scanned.root / "data.bin").write_bytes(b"1" * (1024 * 1024 + 1))
    clamd = Clamd()
    settings.SCITEX_SECURITY_CLAMD = clamd.address
    sweep()
    clamd.close()
    return scanned


NOT_CHECKED = "1 file over 1 MB was not checked"


@pytest.mark.parametrize("who, told", [(None, False), ("member", True)])
def test_the_project_page_tells_members_how_many_files_were_too_large(
    with_a_large_file, who, told
):
    # Arrange
    user = getattr(with_a_large_file, who) if who else None
    # Act
    page = _as(user).get(PAGE)
    # Assert
    assert (page.status_code, NOT_CHECKED in page.content.decode()) == (200, told)


def test_it_tells_them_in_japanese_too(with_a_large_file, compiled_catalogs):
    # Arrange
    client = _as(with_a_large_file.member)
    client.cookies["django_language"] = "ja"
    # Act
    page = client.get(PAGE)
    # Assert
    assert "1 MB を超えるファイル 1 件は、ウイルス検査をしていません。" in (
        page.content.decode()
    )


def test_it_says_nothing_of_it_while_the_scan_is_off(with_a_large_file, settings):
    # Arrange
    settings.SCITEX_HUB_FILE_SCAN_ENABLED = False
    # Act
    page = _as(with_a_large_file.member).get(PAGE)
    # Assert
    assert NOT_CHECKED not in page.content.decode()


def test_the_project_page_does_not_name_it_to_a_visitor(scanned):
    # Arrange
    # Act
    page = _as(None).get(PAGE)
    # Assert
    assert (page.status_code, FOUND in page.content.decode()) == (200, False)


@pytest.mark.parametrize(
    "who, shown", [("stranger", False), (None, False), ("member", True)]
)
def test_a_readme_with_a_finding_is_shown_to_members_only(
    scanned, settings, who, shown
):
    # Arrange
    (scanned.root / "README.md").write_bytes(EICAR)
    clamd = Clamd()
    settings.SCITEX_SECURITY_CLAMD = clamd.address
    sweep()
    clamd.close()
    # Act
    page = _as(getattr(scanned, who) if who else None).get(f"{PAGE}?view=repository")
    # Assert
    assert (page.status_code, TRACE in page.content.decode()) == (200, shown)


# --- git diffs --------------------------------------------------------------


@pytest.mark.parametrize("who, shown", [(None, False), ("member", True)])
def test_the_commit_page_shows_its_lines_to_members_only(scanned, who, shown):
    # Arrange
    commit = _git(scanned.root, "rev-parse", "HEAD")
    # Act
    page = _as(getattr(scanned, who) if who else None).get(f"{PAGE}commit/{commit}/")
    # Assert
    text = page.content.decode()
    assert ("clean notes" in text, TRACE in text) == (True, shown)


@pytest.mark.parametrize("path", ["", BAD, "."])
@pytest.mark.parametrize("who, shown", [(None, False), ("member", True)])
def test_the_diff_api_shows_its_lines_to_members_only(scanned, who, shown, path):
    # Arrange
    query = {"from": "main", "to": "develop", "path": path}
    # Act
    response = _as(getattr(scanned, who) if who else None).get(
        f"{PAGE}api/git/diff/", query
    )
    # Assert
    answer = response.json()
    assert (answer["success"], TRACE in answer["diff"]) == (True, shown)


@pytest.mark.parametrize("who, shown", [(None, False), ("member", True)])
def test_a_pull_request_shows_its_lines_to_members_only(scanned, who, shown):
    # Arrange
    PullRequest.objects.create(
        project=scanned.project,
        number=1,
        title="t",
        author=scanned.owner,
        source_branch="develop",
        target_branch="main",
    )
    # Act
    page = _as(getattr(scanned, who) if who else None).get(f"{PAGE}pull/1/?tab=files")
    # Assert
    text = page.content.decode()
    assert ("clean notes" in text, TRACE in text) == (True, shown)


# --- zips and signed links --------------------------------------------------


def _zip(response) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(_body(response)))


def test_the_download_zip_leaves_it_out_for_a_stranger(scanned):
    # Arrange
    # Act
    names = _zip(_as(scanned.stranger).get(f"{PAGE}archive.zip")).namelist()
    # Assert
    assert names == ["README.md", "notes.txt", LEFT_OUT]


def test_the_download_zip_says_what_is_missing(scanned):
    # Arrange
    # Act
    archive = _zip(_as(scanned.stranger).get(f"{PAGE}archive.zip"))
    # Assert
    assert archive.read(LEFT_OUT).decode().splitlines()[-2:] == ["link.txt", BAD]


def test_the_download_zip_is_whole_for_a_member(scanned):
    # Arrange
    # Act
    names = _zip(_as(scanned.member).get(f"{PAGE}archive.zip")).namelist()
    # Assert
    assert names == ["README.md", "link.txt", "notes.txt", BAD]


def test_the_signed_export_leaves_it_out_for_a_stranger(scanned):
    # Arrange
    token = _export._signer().sign_object(
        {"p": scanned.project.pk, "u": scanned.stranger.pk}
    )
    # Act
    names = _zip(Client().get(f"/signed/exports/{token}")).namelist()
    # Assert
    assert names == ["README.md", "notes.txt", LEFT_OUT]


def test_a_signed_file_link_works_for_a_member(scanned):
    # Arrange
    token, _until = _transfer.download_token(scanned.project, BAD, scanned.member)
    # Act
    response = Client().get(f"/signed/files/{token}")
    # Assert
    assert _body(response) == EICAR + b"\n"


def test_a_signed_file_link_stops_when_the_membership_ends(scanned):
    # Arrange
    token, _until = _transfer.download_token(scanned.project, BAD, scanned.member)
    ProjectMembership.objects.all().delete()
    # Act
    response = Client().get(f"/signed/files/{token}")
    # Assert
    assert response.status_code == 404


# --- a copy for another account ---------------------------------------------


def test_a_copy_for_a_stranger_is_refused_with_the_file_named(scanned):
    # Arrange
    # Act
    # Assert
    with pytest.raises(project_copy.CopyRefused, match=BAD):
        project_copy.plan_copy(scanned.owner, scanned.project, "kept-stranger")


def test_a_copy_for_a_member_is_planned(scanned):
    # Arrange
    # Act
    record = project_copy.plan_copy(scanned.owner, scanned.project, "kept-member")
    # Assert
    assert record.status == record.Status.PENDING


# --- the public Live Paper --------------------------------------------------


@pytest.mark.parametrize("held, status", [(True, 404), (False, 200)])
def test_the_public_live_paper_waits_while_a_file_is_held(
    scanned, settings, held, status
):
    # Arrange
    pytest.importorskip("scitex_live_paper")
    settings.SCITEX_HUB_SHOWCASE_PROJECT = "kept-owner/paper"
    bundle = scanned.root / "data/live_paper/bundle"
    bundle.mkdir(parents=True)
    (bundle / "claims.json").write_text("[]")
    (bundle / "manuscript.tex").write_text("A paper.")
    if not held:
        (scanned.root / BAD).unlink()
    # Act
    response = _as(None).get(f"{PAGE}live/api/ping")
    # Assert
    assert response.status_code == status


# EOF
