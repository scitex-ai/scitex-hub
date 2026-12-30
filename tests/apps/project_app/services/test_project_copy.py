"""Copying a project, files and history, to another account.

Each test drives the real view (``/<owner>/<slug>/copy/``) or the service
against a real git repository and a real working tree under a temporary
BASE_DIR; no mocks. The copy runs inline (``PROJECT_COPY_INLINE``) right
after the request commits, as the worker thread would.

Attacker moves covered: a non-owner, the target and an anonymous visitor
asking for a copy (IDOR); a symlink pointing out of the project; a nested
repository's ``.git``; a name that breaks the project-name rule; a target
over its project or storage quota. Fidelity: every branch, tag and the
checked-out branch; every working-tree byte, including uncommitted edits and
``data/``. The source tree, ``.git`` included, is hashed before and after.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.project_app.models import Project, ProjectCopy, ProjectMembership

pytestmark = pytest.mark.django_db(transaction=True)

PASSWORD = "Copy-Horse-Battery-51"  # pragma: allowlist secret


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def _hash_listing(root: Path, *, skip_git: bool) -> dict[str, str]:
    """``relative path -> sha256 (file) | '->link' (symlink)`` for everything."""
    listing = {}
    for base, dirs, names in os.walk(root, followlinks=False):
        if skip_git:
            dirs[:] = [d for d in dirs if d != ".git"]
        for name in dirs + names:
            path = Path(base) / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                listing[rel] = "->" + os.readlink(path)
            elif path.is_file():
                listing[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return listing


@pytest.fixture
def env(settings, tmp_path):
    settings.BASE_DIR = str(tmp_path)
    settings.PROJECT_COPY_INLINE = True
    settings.GITEA_TOKEN = ""
    owner = User.objects.create_user("copy-owner", password=PASSWORD)
    target = User.objects.create_user("copy-target", password=PASSWORD)
    stranger = User.objects.create_user("copy-stranger", password=PASSWORD)
    project = Project.objects.create(
        name="study", slug="study", owner=owner, visibility="private"
    )
    tree = tmp_path / "data" / "users" / "copy-owner" / "proj" / "study"
    tree.mkdir(parents=True, exist_ok=True)
    _git(tree, "init", "-q", "-b", "main")
    _git(tree, "config", "user.name", "Owner")
    _git(tree, "config", "user.email", "owner@example.org")
    (tree / "README.md").write_text("# study\n")
    (tree / "scripts").mkdir()
    (tree / "scripts" / "run.py").write_text("print('v1')\n")
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "-m", "first")
    _git(tree, "tag", "v1")
    _git(tree, "checkout", "-q", "-b", "develop")
    (tree / "scripts" / "run.py").write_text("print('v2')\n")
    _git(tree, "commit", "-q", "-am", "second")
    # Uncommitted and untracked work, data, a Live Paper bundle.
    (tree / "scripts" / "run.py").write_text("print('v3, not committed')\n")
    (tree / "data" / "live_paper" / "bundle").mkdir(parents=True)
    (tree / "data" / "live_paper" / "bundle" / "paper.pdf").write_bytes(
        os.urandom(300_000)
    )
    (tree / "data" / "raw.bin").write_bytes(os.urandom(50_000))
    (tree / "notes with spaces.txt").write_text("hello\n")
    # Symlinks: one inside the project, one leaving it.
    os.symlink("scripts/run.py", tree / "inside-link")
    outside = tmp_path / "secret.txt"
    outside.write_text("not yours\n")
    os.symlink(str(outside), tree / "escape-abs")
    os.symlink("../../../../../secret.txt", tree / "escape-rel")
    # A nested repository's metadata.
    (tree / "vendor" / "lib" / ".git").mkdir(parents=True)
    (tree / "vendor" / "lib" / ".git" / "config").write_text("[core]\n")
    (tree / "vendor" / "lib" / "lib.py").write_text("x = 1\n")
    return {
        "owner": owner,
        "target": target,
        "stranger": stranger,
        "project": project,
        "tree": tree,
        "data": tmp_path / "data" / "users",
    }


def _client(user) -> Client:
    client = Client()
    client.force_login(user)
    return client


def _copy(env, user, target="copy-target", name="study"):
    return _client(user).post(
        "/copy-owner/study/copy/", {"target": target, "name": name}
    )


def _dest(env, owner="copy-target", name="study") -> Path:
    return env["data"] / owner / "proj" / name


# ── authorization ──────────────────────────────────────────────────────


def test_a_stranger_cannot_copy_a_private_project(env):
    # Arrange
    user = env["stranger"]
    # Act
    response = _copy(env, user, target="copy-stranger")
    # Assert
    assert response.status_code == 404


def test_the_target_cannot_pull_a_copy(env):
    # Arrange
    user = env["target"]
    # Act
    _copy(env, user)
    # Assert
    assert not ProjectCopy.objects.exists()


def test_an_anonymous_visitor_is_sent_to_sign_in(env):
    # Arrange
    client = Client()
    # Act
    response = client.post("/copy-owner/study/copy/", {"target": "x", "name": "y"})
    # Assert
    assert response.status_code == 302 and not ProjectCopy.objects.exists()


def test_a_name_sent_with_the_form_is_ignored(env):
    # Arrange
    user = env["owner"]
    # Act
    _copy(env, user, name="../escape")
    # Assert
    assert ProjectCopy.objects.get().target_label == "copy-target/study"


def test_a_target_name_with_a_path_finds_no_account(env):
    # Arrange
    user = env["owner"]
    # Act
    response = _copy(env, user, target="../copy-target")
    # Assert
    assert response.status_code == 400 and not ProjectCopy.objects.exists()


def test_an_unknown_target_account_is_refused(env):
    # Arrange
    user = env["owner"]
    # Act
    response = _copy(env, user, target="nobody-here")
    # Assert
    assert response.status_code == 400


def test_a_taken_name_in_the_target_account_gets_a_copy_suffix(env):
    # Arrange
    Project.objects.create(name="study", slug="study", owner=env["target"])
    # Act
    _copy(env, env["owner"])
    # Assert
    assert ProjectCopy.objects.get().target_label == "copy-target/study-copy"


def test_a_target_at_its_project_quota_is_refused(env):
    # Arrange
    from apps.workspace.console_app.models import UserQuota

    UserQuota.objects.create(user=env["target"], max_projects=0)
    # Act
    response = _copy(env, env["owner"])
    # Assert
    assert response.status_code == 400 and not ProjectCopy.objects.exists()


def test_a_copy_larger_than_the_target_storage_is_refused(env):
    # Arrange
    from apps.workspace.console_app.models import UserQuota

    UserQuota.objects.create(user=env["target"], storage_total_gb=0)
    # Act
    response = _copy(env, env["owner"])
    # Assert
    assert response.status_code == 400 and not ProjectCopy.objects.exists()


def test_only_the_actor_sees_the_progress_page(env):
    # Arrange
    _copy(env, env["owner"])
    record = ProjectCopy.objects.get()
    # Act
    response = _client(env["stranger"]).get(f"/copy-owner/study/copy/{record.pk}/")
    # Assert
    assert response.status_code == 404


# ── the copy ───────────────────────────────────────────────────────────


@pytest.fixture
def copied(env):
    before = _hash_listing(env["tree"], skip_git=False)
    response = _copy(env, env["owner"])
    env["response"] = response
    env["before"] = before
    env["record"] = ProjectCopy.objects.get()
    return env


def test_the_copy_finishes(copied):
    # Arrange
    record = copied["record"]
    # Act
    record.refresh_from_db()
    # Assert
    assert record.status == ProjectCopy.Status.DONE, record.error


def test_the_copy_is_a_private_project_of_the_target(copied):
    # Arrange
    owner = copied["target"]
    # Act
    project = Project.objects.get(owner=owner, slug="study")
    # Assert
    assert project.visibility == "private"


def test_the_copy_has_no_collaborators(copied):
    # Arrange
    project = Project.objects.get(owner=copied["target"], slug="study")
    # Act
    members = ProjectMembership.objects.filter(project=project).count()
    # Assert
    assert members == 0


def test_the_source_tree_and_repository_are_unchanged(copied):
    # Arrange
    before = copied["before"]
    # Act
    after = _hash_listing(copied["tree"], skip_git=False)
    # Assert
    assert after == before


def test_every_working_tree_byte_is_copied(copied):
    # Arrange
    expected = {
        path: digest
        for path, digest in _hash_listing(copied["tree"], skip_git=True).items()
        if not path.startswith(("escape-", "vendor/lib/.git"))
    }
    # Act
    actual = _hash_listing(_dest(copied), skip_git=True)
    # Assert
    assert actual == expected


def test_every_branch_and_tag_is_copied(copied):
    # Arrange
    refs = [
        "for-each-ref",
        "--format=%(refname) %(objectname)",
        "refs/heads",
        "refs/tags",
    ]
    # Act
    copy_refs = _git(_dest(copied), *refs)
    # Assert
    assert copy_refs == _git(copied["tree"], *refs)


def test_the_copy_is_on_the_source_branch(copied):
    # Arrange
    dest = _dest(copied)
    # Act
    branch = _git(dest, "symbolic-ref", "--short", "HEAD")
    # Assert
    assert branch == "develop"


def test_uncommitted_work_is_still_uncommitted_in_the_copy(copied):
    # Arrange
    dest = _dest(copied)
    # Act
    status = _git(dest, "status", "--porcelain", "--", "scripts/run.py")
    # Assert
    assert status == "M scripts/run.py"


def test_a_symlink_leaving_the_project_is_not_copied(copied):
    # Arrange
    dest = _dest(copied)
    # Act
    present = [p for p in ("escape-abs", "escape-rel") if os.path.lexists(dest / p)]
    # Assert
    assert present == []


def test_a_symlink_inside_the_project_stays_a_symlink(copied):
    # Arrange
    link = _dest(copied) / "inside-link"
    # Act
    text = os.readlink(link)
    # Assert
    assert text == "scripts/run.py"


def test_a_nested_repository_metadata_is_left_out(copied):
    # Arrange
    dest = _dest(copied)
    # Act
    exists = (dest / "vendor" / "lib" / ".git").exists()
    # Assert
    assert exists is False


def test_the_left_out_items_are_listed_for_the_actor(copied):
    # Arrange
    record = copied["record"]
    record.refresh_from_db()
    # Act
    paths = sorted(item["path"] for item in record.skipped)
    # Assert
    assert paths == ["escape-abs", "escape-rel", "vendor/lib/.git"]


def test_the_copy_is_audited_with_its_source_commit(copied):
    # Arrange
    record = copied["record"]
    record.refresh_from_db()
    # Act
    head = record.source_head
    # Assert
    assert head == _git(copied["tree"], "rev-parse", "HEAD")


def test_the_settings_page_offers_copy_to_the_owner(env):
    # Arrange
    client = _client(env["owner"])
    # Act
    html = client.get("/copy-owner/study/settings/").content.decode()
    # Assert
    assert "data-project-copy" in html


def test_the_owner_can_copy_to_themselves_under_a_new_name(env):
    # Arrange
    user = env["owner"]
    # Act
    _copy(env, user, target="copy-owner", name="study-copy")
    # Assert
    assert Project.objects.filter(owner=user, slug="study-copy").exists()
