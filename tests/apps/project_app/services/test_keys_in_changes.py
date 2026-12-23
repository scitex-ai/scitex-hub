"""Keys in changes: a public project stops them, a private one tells its owner.

Real projects on disk, real git repositories, real requests and Django's own
in-memory outbox; no key here is a real one, and each is put together at run
time.
"""

import json
import subprocess

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import KeyFinding, Project
from apps.infra.project_app.services import (
    file_changes,
    git_service,
    key_findings,
    key_mail,
)
from apps.infra.project_app.services.keys_in_changes import (
    KeysInChange,
    check_commit,
    check_move,
    check_save,
    checked_options,
    found_in_diff,
)

pytestmark = pytest.mark.django_db

KEY = "gh" + "p_" + "aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbCdE"
OTHER = "gh" + "p_" + "zY8xW6vU4tS2rQ0pN9mL7kJ5hG3fD1sAqWeR"
BEGIN = "-----BEGIN " + "PRIVATE KEY-----"
END = "-----END " + "PRIVATE KEY-----"


def _git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True
    ).stdout


@pytest.fixture
def lab(tmp_path):
    owner = User.objects.create_user("kc-owner", "owner@example.org", password="x")
    with override_settings(BASE_DIR=tmp_path):
        row = Project.objects.create(name="lab", slug="lab", owner=owner)
        root = row.get_local_path()
        root.mkdir(parents=True, exist_ok=True)
        if not (root / ".git").exists():
            _git(root, "init", "-q")
        _git(root, "config", "user.email", "a@example.org")
        _git(root, "config", "user.name", "a")
        (root / "notes.md").write_text("Nothing secret.\n")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "one")
        mail.outbox.clear()
        yield Project.objects.get(pk=row.pk)


def _public(project):
    Project.objects.filter(pk=project.pk).update(visibility="public")
    return project.get_local_path()


@pytest.fixture
def public(lab):
    return _public(lab)


@pytest.fixture
def private(lab):
    return lab.get_local_path()


@pytest.fixture
def client(lab):
    client = Client()
    client.force_login(lab.owner)
    return client


def _stopped(check, *args):
    """What *check* stopped, or ``None`` when it let the change in."""
    try:
        check(*args)
    except KeysInChange as stopped:
        return stopped
    return None


# -- one file, public project ------------------------------------------------


def test_a_key_is_not_saved_into_a_public_project(public):
    # Arrange
    text = f"x = 1\ntoken = '{KEY}'\n"
    # Act
    stopped = _stopped(check_save, public / "run.py", text)
    # Assert
    assert "GitHub token in run.py, line 2" in str(stopped)


def test_the_answer_does_not_hold_the_key(public):
    # Arrange
    # Act
    stopped = _stopped(check_save, public / "run.py", KEY)
    # Assert
    assert KEY[4:20] not in str(stopped) + repr(stopped.found)


def test_the_database_does_not_hold_the_key(public):
    # Arrange
    _stopped(check_save, public / "run.py", KEY)
    # Act
    kept = str(list(KeyFinding.objects.values()))
    # Assert
    assert KEY[4:20] not in kept


def test_a_key_that_stood_there_does_not_stop_another_edit(public):
    # Arrange
    (public / "run.py").write_text(f"{KEY}\n")
    # Act
    result = check_save(public / "run.py", f"# new line\n{KEY}\n")
    # Assert
    assert result is None


def test_a_file_outside_every_project_is_not_looked_at(public, tmp_path):
    # Arrange
    # Act
    result = check_save(tmp_path / "data" / "users" / "kc-owner" / "a.txt", KEY)
    # Assert
    assert result is None


def test_a_file_moved_in_from_the_users_downloads_is_stopped(public):
    # Arrange: <user>/Downloads stands beside <user>/proj/<project>
    folder = public.parents[1] / "Downloads" / "set"
    folder.mkdir(parents=True)
    (folder / "a.env").write_text(KEY)
    # Act
    stopped = _stopped(check_move, folder, public / "set")
    # Assert
    assert [f.path for f in stopped.found] == ["set/a.env"]


# -- "not a real key" --------------------------------------------------------


def _answer(project, user=None):
    ids = KeyFinding.objects.filter(project=project).values_list("pk", flat=True)
    return key_findings.not_real(project, user or project.owner, ids)


def test_a_place_called_not_real_is_let_in(lab, public):
    # Arrange
    _stopped(check_save, public / "run.py", f"a\n{KEY}\n")
    _answer(lab)
    # Act
    result = check_save(public / "run.py", f"a\nb\n{KEY}\n")
    # Assert
    assert result is None


def test_the_answer_is_not_about_another_file(lab, public):
    # Arrange
    _stopped(check_save, public / "run.py", KEY)
    _answer(lab)
    # Act
    # Assert
    with pytest.raises(KeysInChange):
        check_save(public / "other.py", KEY)


def test_the_answer_is_not_about_another_key(lab, public):
    # Arrange
    _stopped(check_save, public / "run.py", KEY)
    _answer(lab)
    # Act
    # Assert
    with pytest.raises(KeysInChange):
        check_save(public / "run.py", OTHER)


def test_two_private_keys_are_two_places():
    # Arrange
    one = f"{BEGIN}\n{'aB3dE5gH7j' * 6}\n{END}"
    two = f"{BEGIN}\n{'zY8xW6vU4t' * 6}\n{END}"
    # Act
    found = key_findings.find_in_text(f"{one}\n{two}\n", "keys.pem")
    # Assert
    assert len({f.place for f in found}) == 2


def test_only_the_owner_may_answer(lab, public):
    # Arrange
    member = User.objects.create_user("kc-member", password="x")
    _stopped(check_save, public / "run.py", KEY)
    # Act
    # Assert
    with pytest.raises(PermissionError):
        _answer(lab, member)


def test_the_answer_counts_for_the_publication_too(lab, private):
    # Arrange
    (private / "run.py").write_text(KEY)
    key_findings.remember(lab, key_findings.find_in_text(KEY, "run.py"), saved=False)
    _answer(lab)
    lab.visibility = "public"
    # Act
    lab.save()
    # Assert
    assert Project.objects.get(pk=lab.pk).visibility == "public"


def test_the_page_lists_the_place(lab, public, client):
    # Arrange
    _stopped(check_save, public / "run.py", f"a\n{KEY}")
    # Act
    page = client.get("/kc-owner/lab/settings/keys/").content.decode()
    # Assert
    assert ("run.py" in page, "line 2: GitHub token" in page) == (True, True)


def test_the_page_takes_the_answer(lab, public, client):
    # Arrange
    _stopped(check_save, public / "run.py", KEY)
    finding = KeyFinding.objects.get()
    # Act
    client.post("/kc-owner/lab/settings/keys/", {"finding": finding.pk})
    # Assert
    assert KeyFinding.objects.get().not_real_by == lab.owner


def test_the_page_is_not_there_for_someone_else(lab, public):
    # Arrange
    other = Client()
    other.force_login(User.objects.create_user("kc-other", password="x"))
    # Act
    answer = other.get("/kc-owner/lab/settings/keys/")
    # Assert
    assert answer.status_code == 404


# -- the ways into a project -------------------------------------------------


def test_the_editor_is_told_why_it_was_not_saved(lab, public, client):
    # Arrange
    body = {"project_id": lab.pk, "path": "run.py", "content": KEY}
    # Act
    answer = client.post(
        reverse("workspace_api:save_file"),
        json.dumps(body),
        content_type="application/json",
    )
    # Assert
    assert (answer.status_code, (public / "run.py").exists()) == (422, False)


def test_an_upload_is_stopped(public, client):
    # Arrange
    file = SimpleUploadedFile("a.env", KEY.encode())
    # Act
    answer = client.post("/kc-owner/lab/api/files/upload/", {"file": file})
    # Assert
    assert (answer.status_code, (public / "a.env").exists()) == (422, False)


def test_an_upload_without_a_key_arrives_whole(public, client):
    # Arrange
    file = SimpleUploadedFile("a.txt", b"all of it")
    # Act
    client.post("/kc-owner/lab/api/files/upload/", {"file": file})
    # Assert
    assert (public / "a.txt").read_bytes() == b"all of it"


def test_the_new_file_page_keeps_the_text_and_says_why(public, client):
    # Arrange
    form = {"directory": "", "file_name": "run.py", "content": f"mine\n{KEY}"}
    # Act
    answer = client.post("/kc-owner/lab/new-file/", form)
    # Assert
    assert (answer.status_code, b"run.py, line 2" in answer.content) == (400, True)


def test_an_agent_writing_through_the_api_is_stopped(lab, public):
    # Arrange
    _row, raw = APIKey.create_key(lab.owner, "files", scopes=["hub:files:write"])
    # Act
    answer = Client().post(
        "/api/v1/hub/files",
        json.dumps({"project": "kc-owner/lab", "path": "run.py", "content": KEY}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k-1",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )
    # Assert
    assert (answer.status_code, (public / "run.py").exists()) == (422, False)


# -- commits made by the Hub -------------------------------------------------


def test_the_hub_does_not_commit_a_key_into_a_public_project(public):
    # Arrange
    (public / "run.py").write_text(f"one\n{KEY}\n")
    # Act
    done, why = git_service.git_commit_and_push(public, "mine", push=False)
    # Assert
    assert (done, "run.py, line 2" in why) == (False, True)


def test_a_key_that_was_committed_before_does_not_stop_a_commit(public):
    # Arrange
    (public / "run.py").write_text(f"one\n{KEY}\n")
    _git(public, "add", "-A")
    _git(public, "commit", "-q", "-m", "before")
    (public / "run.py").write_text(f"one\ntwo\n{KEY}\nthree\n")
    _git(public, "add", "-A")
    # Act
    result = check_commit(public)
    # Assert
    assert result == ""


@pytest.fixture
def ours(private, settings):
    """A staged change in a project whose origin is our own Git server."""
    settings.SCITEX_HUB_PUSH_CHECK_ENABLED = True
    settings.SCITEX_HUB_GITEA_WEBHOOK_SECRET = "the secret of these tests"
    settings.GITEA_URL = "http://gitea.invalid:3000"
    _git(private, "remote", "add", "origin", "http://gitea.invalid:3000/a/lab.git")
    (private / "a.md").write_text("text\n")
    _git(private, "add", "-A")
    return private


def test_the_git_server_is_told_which_commit_was_checked(ours):
    # Arrange
    tree = check_commit(ours)
    _git(ours, "commit", "-q", "-m", "two")
    head = _git(ours, "rev-parse", "HEAD").decode().strip()
    # Act
    options = checked_options(ours, tree)
    # Assert
    assert (options[0], options[1].split(":")[0]) == ("-o", f"scitex-checked={head}")


def test_a_commit_with_more_than_was_checked_is_not_named(ours):
    # Arrange
    tree = check_commit(ours)
    (ours / "b.md").write_text("staged after the check\n")
    _git(ours, "add", "-A")
    _git(ours, "commit", "-q", "-m", "two")
    # Act
    options = checked_options(ours, tree)
    # Assert
    assert options == []


def test_another_git_server_gets_no_option(ours):
    # Arrange
    _git(ours, "remote", "set-url", "origin", "https://git.example.org/a/lab.git")
    tree = check_commit(ours)
    _git(ours, "commit", "-q", "-m", "two")
    # Act
    options = checked_options(ours, tree)
    # Assert
    assert options == []


def test_no_option_while_pushes_are_not_checked(ours, settings):
    # Arrange
    settings.SCITEX_HUB_PUSH_CHECK_ENABLED = False
    tree = check_commit(ours)
    _git(ours, "commit", "-q", "-m", "two")
    # Act
    options = checked_options(ours, tree)
    # Assert
    assert options == []


def test_a_commit_into_a_private_project_is_made(private):
    # Arrange
    (private / "run.py").write_text(KEY)
    # Act
    done, _why = git_service.git_commit_and_push(private, "mine", push=False)
    # Assert
    assert done


# -- private project: one mail -----------------------------------------------


@pytest.fixture
def saved(private, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        check_save(private / "run.py", f"a\n{KEY}\n")
    return private


def test_a_private_project_saves_it_and_its_owner_gets_a_mail(saved):
    # Arrange
    # Act
    letters = [(m.to, m.subject) for m in mail.outbox]
    # Assert
    assert letters == [
        (["owner@example.org"], "SciTeX: a key was found in your project")
    ]


def test_the_mail_names_the_place(saved):
    # Arrange
    # Act
    text = mail.outbox[0].body
    # Assert
    assert "- GitHub token in run.py, line 2" in text


def test_the_mail_does_not_hold_the_key(saved):
    # Arrange
    # Act
    letter = mail.outbox[0].message().as_string()
    # Assert
    assert KEY[4:20] not in letter


def test_the_same_place_is_told_once(saved, django_capture_on_commit_callbacks):
    # Arrange
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        check_save(saved / "run.py", f"a\nb\n{KEY}\n")
    # Assert
    assert len(mail.outbox) == 1


def test_a_mail_that_failed_is_tried_again(lab, private):
    # Arrange
    key_findings.remember(lab, key_findings.find_in_text(KEY, "run.py"), saved=True)
    with override_settings(
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        EMAIL_HOST="127.0.0.1",
        EMAIL_PORT=1,
        SCITEX_HUB_MAIL_SEND_RETRIES=0,
    ):
        key_mail.tell_owner(lab)
    # Act
    sent = key_mail.tell_owner(lab)
    # Assert
    assert (sent, len(mail.outbox)) == (True, 1)


def test_a_stopped_change_sends_no_mail(public, django_capture_on_commit_callbacks):
    # Arrange
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        _stopped(check_save, public / "run.py", KEY)
    # Assert
    assert mail.outbox == []


def test_what_the_ai_left_behind_is_told(
    lab, public, django_capture_on_commit_callbacks
):
    # Arrange
    lab.refresh_from_db()
    # Act
    with django_capture_on_commit_callbacks(execute=True):
        with file_changes.recorded(lab, actor=file_changes.ACTOR_AGENT):
            (public / "out.log").write_text(KEY)
    # Assert
    assert "everyone can read it" in mail.outbox[0].body


# -- reading a diff ----------------------------------------------------------


def _log(root):
    text = _git(root, "log", "-p", "-c", "-U0", "--format=commit %H")
    return [(f.path, f.line) for f, _c in found_in_diff(text.split(b"\n"))]


def test_the_line_number_is_that_of_the_file(private):
    # Arrange
    (private / "run.py").write_text("1\n2\n3\n4\n5\n")
    _git(private, "add", "-A")
    _git(private, "commit", "-q", "-m", "two")
    (private / "run.py").write_text(f"0\n1\n2\n3\n{KEY}\n5\n")
    _git(private, "commit", "-q", "-am", "three")
    # Act
    found = _log(private)
    # Assert
    assert found == [("run.py", 5)]


def test_a_line_that_looks_like_a_head_is_text(private):
    # Arrange
    (private / "run.py").write_text(f"++ b/wrong\n@@ -1 +1 @@\n{KEY}\n")
    _git(private, "add", "-A")
    _git(private, "commit", "-q", "-m", "two")
    # Act
    found = _log(private)
    # Assert
    assert found == [("run.py", 3)]


def test_a_file_name_with_quotes_and_tabs_is_read(private):
    # Arrange
    (private / 'a "b"\tc.py').write_text(KEY)
    _git(private, "add", "-A")
    _git(private, "commit", "-q", "-m", "two")
    # Act
    found = _log(private)
    # Assert
    assert found == [('a "b"\N{REPLACEMENT CHARACTER}c.py', 1)]


def test_a_key_written_while_merging_is_found(private):
    # Arrange
    base = _git(private, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()
    _git(private, "checkout", "-q", "-b", "side")
    (private / "side.md").write_text("side\n")
    _git(private, "add", "-A")
    _git(private, "commit", "-q", "-m", "side")
    _git(private, "checkout", "-q", base)
    (private / "main.md").write_text("main\n")
    _git(private, "add", "-A")
    _git(private, "commit", "-q", "-m", "main")
    _git(private, "merge", "-q", "--no-commit", "--no-ff", "side")
    (private / "notes.md").write_text(f"Nothing secret.\n{KEY}\n")
    _git(private, "add", "-A")
    _git(private, "commit", "-q", "-m", "merge")
    # Act
    found = _log(private)
    # Assert
    assert found == [("notes.md", 2)]


def test_a_file_outside_the_projects_is_never_read(tmp_path):
    # Arrange
    from apps.infra.project_app.services.keys_in_changes import _on_disk

    outside = tmp_path / "outside.txt"
    outside.write_text("anything\n")
    # Act
    content = _on_disk(outside)
    # Assert
    assert content == b""
