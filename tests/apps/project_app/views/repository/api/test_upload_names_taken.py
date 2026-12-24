"""Uploads ask before they replace a file: every way into a project.

Real users, projects and files on disk, real requests through the URLconf, and
a real web server on this machine for the download.
"""

import http.server
import json
import threading

import pytest
import requests
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.placing_files import NamesTaken
from apps.infra.project_app.services.writer_workspace_layout import (
    WRITER_WORKSPACE_RELPATH,
)
from apps.infra.project_app.views.repository.api.file_ops_transfer import (
    _place_download,
)
from apps.workspace.writer_app.views.editor.api import upload_bibliography

pytestmark = pytest.mark.django_db

UPLOAD = "/up-ask/lab/api/files/upload/"
KEY = "gh" + "p_" + "aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbCdE"


@pytest.fixture
def lab(tmp_path):
    owner = User.objects.create_user("up-ask", "up-ask@example.org", password="x")
    with override_settings(BASE_DIR=tmp_path):
        project = Project.objects.create(name="lab", slug="lab", owner=owner)
        root = project.get_local_path()
        root.mkdir(parents=True, exist_ok=True)
        (root / "S01.pdf").write_bytes(b"first batch")
        yield project


@pytest.fixture
def root(lab):
    return lab.get_local_path()


@pytest.fixture
def client(lab):
    client = Client()
    client.force_login(lab.owner)
    return client


def _file(name="S01.pdf", content=b"second batch"):
    return SimpleUploadedFile(name, content)


def test_a_taken_name_is_answered_with_409_and_the_name(client, root):
    # Arrange
    body = {"file": [_file(), _file("S02.pdf")]}
    # Act
    answer = client.post(UPLOAD, body)
    # Assert
    data = answer.json()
    assert (
        answer.status_code,
        data["success"],
        data["code"],
        data["conflicts"],
        data["folders"],
        "S01.pdf" in data["error"],
        (root / "S01.pdf").read_bytes(),
        (root / "S02.pdf").exists(),
    ) == (409, False, "names_taken", ["S01.pdf"], [], True, b"first batch", False)


def test_the_message_is_in_the_language_of_the_page(client):
    # Arrange
    client.cookies["django_language"] = "ja"
    # Act
    answer = client.post(UPLOAD, {"file": _file()})
    # Assert
    assert answer.json()["error"] == (
        "何も保存していません。同じ名前のファイルがあります: S01.pdf。"
        "置き換えるか、両方残すかを選んでください。"
    )


def test_replace_puts_the_new_file_in_its_place(client, root):
    # Arrange
    body = {"file": _file(), "path": "S01.pdf", "on_conflict": "replace"}
    # Act
    answer = client.post(UPLOAD, body)
    # Assert
    assert (answer.status_code, answer.json()["files"], _read(root)) == (
        200,
        [
            {
                "requested_path": "S01.pdf",
                "path": "S01.pdf",
                "size": 12,
                "replaced": True,
            }
        ],
        b"second batch",
    )


def _read(root):
    return (root / "S01.pdf").read_bytes()


def test_keep_both_answers_the_final_name(client, root):
    # Arrange
    body = {"file": _file(), "on_conflict": "keep_both"}
    # Act
    answer = client.post(UPLOAD, body)
    # Assert
    assert (answer.json()["path"], (root / "S01 (2).pdf").read_bytes()) == (
        "S01 (2).pdf",
        b"second batch",
    )


def test_an_unknown_choice_is_refused(client, root):
    # Arrange
    body = {"file": _file(), "on_conflict": "overwrite"}
    # Act
    answer = client.post(UPLOAD, body)
    # Assert
    assert (answer.status_code, _read(root)) == (400, b"first batch")


def test_one_folder_for_all_files(client, root):
    # Arrange
    body = {"file": [_file("a.txt"), _file("b.txt")], "path": "figures/"}
    # Act
    answer = client.post(UPLOAD, body)
    # Assert
    assert (
        [one["path"] for one in answer.json()["files"]],
        sorted(p.name for p in (root / "figures").iterdir()),
    ) == (["figures/a.txt", "figures/b.txt"], ["a.txt", "b.txt"])


def test_paths_that_do_not_fit_the_files_are_refused(client, root):
    # Arrange
    body = {"file": [_file("a.txt"), _file("b.txt")], "path": "a.txt"}
    # Act
    answer = client.post(UPLOAD, body)
    # Assert
    assert (answer.status_code, (root / "a.txt").exists()) == (400, False)


@pytest.mark.parametrize(
    ("paths", "status", "conflicts"),
    [(["S01.pdf", "S02.pdf"], 409, ["S01.pdf"]), (["S02.pdf"], 200, [])],
)
def test_names_can_be_checked_before_the_files_are_sent(
    client, paths, status, conflicts
):
    # Arrange
    body = {"check_only": "1", "path": paths}
    # Act
    answer = client.post(UPLOAD, body)
    # Assert
    assert (answer.status_code, answer.json()["conflicts"]) == (status, conflicts)


@pytest.mark.parametrize("choice", ["refuse", "replace", "keep_both"])
def test_a_key_in_a_public_project_is_stopped_whatever_the_choice(lab, choice):
    # Arrange
    Project.objects.filter(pk=lab.pk).update(visibility="public")
    root = lab.get_local_path()
    names = {"refuse": "new.env", "replace": "S01.pdf", "keep_both": "S01.pdf"}
    client = Client()
    client.force_login(lab.owner)
    before = sorted(p.name for p in root.iterdir())
    # Act
    answer = client.post(
        UPLOAD, {"file": _file(names[choice], KEY.encode()), "on_conflict": choice}
    )
    # Assert
    assert (
        answer.status_code,
        sorted(p.name for p in root.iterdir()),
        _read(root),
    ) == (422, before, b"first batch")


def test_a_key_does_not_pass_behind_a_link_to_a_private_project(lab):
    # Arrange
    Project.objects.filter(pk=lab.pk).update(visibility="public")
    other = Project.objects.create(name="other", slug="other", owner=lab.owner)
    there = other.get_local_path()
    there.mkdir(parents=True, exist_ok=True)
    (there / "own.env").write_text(KEY)
    root = lab.get_local_path()
    (root / "a.env").symlink_to(there / "own.env")
    client = Client()
    client.force_login(lab.owner)
    # Act
    answer = client.post(
        UPLOAD, {"file": _file("a.env", KEY.encode()), "on_conflict": "replace"}
    )
    # Assert
    assert (answer.status_code, (root / "a.env").is_symlink()) == (422, True)


# -- a file from a web address -----------------------------------------------


class _Pdf(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "3")
        self.end_headers()
        self.wfile.write(b"web")

    def log_message(self, *args):
        pass


@pytest.fixture
def download():
    server = http.server.HTTPServer(("127.0.0.1", 0), _Pdf)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/S01.pdf"
    try:
        with requests.get(url, stream=True, timeout=5) as response:
            yield url, response
    finally:
        server.shutdown()


def test_a_download_does_not_replace(lab, root, download):
    # Arrange
    _url, response = download
    # Act
    try:
        _place_download(root, "S01.pdf", response, lab.owner, "refuse")
        taken = None
    except NamesTaken as refused:
        taken = refused.names
    # Assert
    assert (taken, _read(root)) == (["S01.pdf"], b"first batch")


def test_a_download_can_be_kept_beside(lab, root, download):
    # Arrange
    _url, response = download
    # Act
    placed = _place_download(root, "S01.pdf", response, lab.owner, "keep_both")
    # Assert
    assert (placed[0].path, (root / "S01 (2).pdf").read_bytes()) == (
        "S01 (2).pdf",
        b"web",
    )


def test_the_address_view_knows_the_choices(client):
    # Arrange
    body = {"url": "https://example.org/a.pdf", "on_conflict": "overwrite"}
    # Act
    answer = client.post(
        "/up-ask/lab/api/files/upload-url/",
        json.dumps(body),
        content_type="application/json",
    )
    # Assert
    assert (answer.status_code, "on_conflict" in answer.json()["error"]) == (400, True)


# -- the "Upload files" page without its script ------------------------------


def test_the_upload_page_asks_in_japanese(client, root):
    # Arrange
    client.cookies["django_language"] = "ja"
    # Act
    answer = client.post("/up-ask/lab/upload/", {"directory": "", "files": _file()})
    # Assert
    page = answer.content.decode()
    assert (
        answer.status_code,
        "両方残す" in page,
        "置き換える" in page,
        _read(root),
    ) == (409, True, True, b"first batch")


def test_the_upload_page_keeps_both(client, root):
    # Arrange
    body = {"directory": "", "files": _file(), "on_conflict": "keep_both"}
    # Act
    answer = client.post("/up-ask/lab/upload/", body)
    # Assert
    assert (answer.status_code, (root / "S01 (2).pdf").exists()) == (302, True)


# -- the other ways that wrote over a file -----------------------------------


def _upload_bibliography(project, **choice):
    """The old writer's routes are mounted for development only."""
    request = RequestFactory().post("/api/x/", {"files": _file("refs.bib"), **choice})
    request.user = project.owner
    answer = upload_bibliography(request, project.pk)
    return answer.status_code, json.loads(answer.content)


@pytest.fixture
def refs(root):
    folder = root / WRITER_WORKSPACE_RELPATH / "00_shared/bib_files"
    folder.mkdir(parents=True)
    (folder / "refs.bib").write_bytes(b"first")
    return folder / "refs.bib"


def test_the_bibliography_upload_asks_too(lab, refs):
    # Arrange
    expected = (409, "names_taken", b"first")
    # Act
    status, data = _upload_bibliography(lab)
    # Assert
    assert (status, data["code"], refs.read_bytes()) == expected


def test_the_bibliography_upload_keeps_both(lab, refs):
    # Arrange
    expected = (200, ["refs (2).bib"], b"first")
    # Act
    status, data = _upload_bibliography(lab, on_conflict="keep_both")
    # Assert
    assert (status, data["files"], refs.read_bytes()) == expected


@pytest.mark.parametrize(
    ("action", "body"),
    [
        ("create", {"path": "S01.pdf", "content": "x"}),
        ("rename", {"old_path": "new.txt", "new_name": "S01.pdf"}),
        ("move", {"source_path": "new.txt", "dest_path": "S01.pdf"}),
        ("copy", {"source_path": "new.txt", "dest_path": "S01.pdf"}),
    ],
)
def test_the_other_file_actions_do_not_replace(client, root, action, body):
    # Arrange
    (root / "new.txt").write_bytes(b"new")
    # Act
    answer = client.post(
        f"/up-ask/lab/api/files/{action}/",
        json.dumps(body),
        content_type="application/json",
    )
    # Assert
    assert (answer.status_code, _read(root), (root / "new.txt").exists()) == (
        400,
        b"first batch",
        True,
    )


def test_a_file_is_renamed_moved_and_copied(client, root):
    # Arrange
    steps = [
        ("rename", {"old_path": "S01.pdf", "new_name": "a.pdf"}),
        ("move", {"source_path": "a.pdf", "dest_path": "in/b.pdf"}),
        ("copy", {"source_path": "in/b.pdf", "dest_path": "c.pdf"}),
    ]
    # Act
    answers = [
        client.post(
            f"/up-ask/lab/api/files/{action}/",
            json.dumps(body),
            content_type="application/json",
        ).status_code
        for action, body in steps
    ]
    # Assert
    assert (
        answers,
        (root / "in/b.pdf").read_bytes(),
        (root / "c.pdf").read_bytes(),
        (root / "a.pdf").exists(),
    ) == ([200, 200, 200], b"first batch", b"first batch", False)


def test_two_pastes_within_one_second_are_both_kept(lab, client, root):
    # Arrange
    body = {"project_id": lab.pk, "files": [_file("a.png", b"1"), _file("a.png", b"2")]}
    # Act
    paths = client.post(reverse("console_app:api_paste_upload"), body).json()["paths"]
    # Assert
    assert [(root / path).read_bytes() for path in paths] == [b"1", b"2"]
