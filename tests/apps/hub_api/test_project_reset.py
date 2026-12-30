"""/api/v1/hub/projects/reset: 「初期状態に戻す」 returns a project to its start.

Every call goes over HTTP through the Hub's full middleware and URLconf, with
real users, real API keys and a real Git repository under a temporary
``BASE_DIR``: no handler is called directly. The repository has a first
commit (README, a primary data file, an app template under ``.scitex/``),
later work committed on top, uncommitted edits, and untracked app outputs.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.llm_app.models import AssistantStep, ChatMessage, ChatSession
from apps.infra.project_app.models import Project, ProjectMembership

API = "/api/v1/hub/projects/reset"
PROJECT = "pr-owner/lab"
PASSWORD = "TestPass123!"  # pragma: allowlist secret
INITIAL_FILES = [
    ".gitignore",
    ".scitex/writer/main.tex",
    "README.md",
    "data/raw.csv",
]


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


def git(root: Path, *args: str) -> str:
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.org",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.org",
        "HOME": str(root.parent),
        "PATH": "/usr/bin:/bin:/usr/local/bin",
    }
    return subprocess.run(
        ["git", *args], cwd=root, env=env, check=True, capture_output=True, text=True
    ).stdout


def write(root: Path, relative: str, text: str) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def make_worked_on_project(root: Path) -> None:
    """A first commit, later commits, uncommitted edits and app outputs."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    write(root, "README.md", "# lab\n")
    write(root, "data/raw.csv", "a,b\n1,2\n")
    write(root, ".scitex/writer/main.tex", "\\begin{document}\\end{document}\n")
    write(root, ".gitignore", ".scitex/writer/build/\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Initial commit")
    # Later work, committed.
    write(root, "README.md", "# lab\n\nResults below.\n")
    write(root, "results/fig.txt", "figure\n")
    git(root, "rm", "-q", "data/raw.csv")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Work")
    # Uncommitted edits and app outputs.
    write(root, "README.md", "# lab\n\nDraft.\n")
    write(root, "notes.txt", "scratch\n")
    write(root, ".scitex/seri/drafts/issue-1.json", "{}\n")
    write(root, ".scitex/writer/build/main.pdf", "%PDF\n")
    write(root, ".scitex/clew/project-id", "scope-123\n")


def commit_count(root: Path) -> int:
    return int(git(root, "rev-list", "--count", "HEAD").strip())


class ProjectResetTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="pr-owner", password=PASSWORD)
        cls.writer = User.objects.create_user(username="pr-writer", password=PASSWORD)
        cls.staff = User.objects.create_user(
            username="pr-staff", password=PASSWORD, is_staff=True
        )
        cls.project = Project.objects.create(
            slug="lab", owner=cls.owner, name="lab", visibility="private"
        )
        for user in (cls.writer, cls.staff):
            ProjectMembership.objects.create(
                project=cls.project, user=user, permission_level="write"
            )

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        overrides = override_settings(
            BASE_DIR=Path(tmp.name), SCITEX_HUB_PROJECT_RESET_ENABLED=True
        )
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.root = Path(tmp.name) / "data" / "users" / "pr-owner" / "proj" / "lab"
        make_worked_on_project(self.root)
        self.client = Client()

    def _key(self, user):
        _row, raw = APIKey.create_key(user, "reset", scopes=["hub:projects:write"])
        return raw

    def _reset(self, user=None, key="k-1", **body):
        return self.client.post(
            API,
            json.dumps({"project": PROJECT, **body}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
            **_auth(self._key(user or self.owner)),
        )

    def _conversation(self, user, project_ref):
        session = ChatSession.objects.create(user=user, title="about lab")
        ChatMessage.objects.create(
            session=session,
            role="user",
            text="build it",
            history_scope=json.dumps(["dest-1", project_ref]),
        )
        return session

    # -- the reset -------------------------------------------------------------

    def test_reset_restores_the_initial_tree_as_one_new_commit(self):
        # Arrange
        before = commit_count(self.root)
        # Act
        response = self._reset(confirm=PROJECT)
        # Assert
        tracked = git(self.root, "ls-files").split()
        assert (
            response.status_code,
            commit_count(self.root),
            git(self.root, "log", "-1", "--format=%s").strip(),
            git(self.root, "log", "--format=%s").split("\n")[1:3],
            sorted(tracked),
            (self.root / "README.md").read_text(),
            (self.root / "data" / "raw.csv").read_text(),
            git(self.root, "status", "--porcelain"),
        ) == (
            200,
            before + 1,
            "Reset to initial state",
            ["Work", "Initial commit"],
            INITIAL_FILES,
            "# lab\n",
            "a,b\n1,2\n",
            # Only the kept identity (Clew's project id) is left untracked.
            "?? .scitex/clew/\n",
        )

    def test_reset_removes_untracked_app_outputs_and_keeps_identities(self):
        # Act
        response = self._reset(confirm=PROJECT)
        # Assert
        body = response.json()["data"]
        assert (
            response.status_code,
            (self.root / "notes.txt").exists(),
            (self.root / "results").exists(),
            (self.root / ".scitex" / "seri").exists(),
            (self.root / ".scitex" / "writer" / "build").exists(),
            (self.root / ".scitex" / "writer" / "main.tex").exists(),
            (self.root / ".scitex" / "clew" / "project-id").read_text(),
            body["removed_files"],
            sorted(body["removed_untracked"]),
        ) == (
            200,
            False,
            False,
            False,
            False,
            True,
            "scope-123\n",
            ["results/fig.txt"],
            [".scitex/seri/", ".scitex/writer/build/", "notes.txt"],
        )

    def test_reset_starts_a_new_ai_conversation_for_the_project_only(self):
        # Arrange
        about_lab = self._conversation(self.owner, PROJECT)
        about_slug = self._conversation(self.owner, "lab")
        elsewhere = self._conversation(self.owner, "pr-owner/other")
        pending = AssistantStep.objects.create(
            user=self.owner,
            turn_id="00000000-0000-0000-0000-000000000001",
            kind=AssistantStep.KIND_ACTION,
            name="seri_articles_delete",
            project_ref=PROJECT,
            status="needs_confirmation",
            confirm_token="tok-1",  # pragma: allowlist secret
        )
        # Act
        response = self._reset(confirm=PROJECT)
        # Assert
        pending.refresh_from_db()
        archived = dict(
            ChatSession.objects.filter(
                pk__in=[about_lab.pk, about_slug.pk, elsewhere.pk]
            ).values_list("pk", "is_archived")
        )
        assert (
            response.status_code,
            response.json()["data"]["archived_conversations"],
            archived,
            (pending.status, pending.project_ref),
        ) == (
            200,
            2,
            {about_lab.pk: True, about_slug.pk: True, elsewhere.pk: False},
            ("refused", ""),
        )

    def test_dry_run_lists_what_would_change_and_changes_nothing(self):
        # Arrange
        self._conversation(self.owner, PROJECT)
        before = commit_count(self.root)
        # Act
        response = self._reset(dry_run=True)
        # Assert
        data = response.json()["data"]
        assert (
            response.status_code,
            commit_count(self.root),
            (self.root / "notes.txt").exists(),
            data["dry_run"],
            data["removed_files"],
            data["restored_files"],
            data["removed_untracked_count"],
            data["archived_conversations_count"],
            "Reset this project to its initial state?" in data["confirm_text"],
            "results/fig.txt" in data["confirm_text"],
        ) == (
            200,
            before,
            True,
            True,
            ["results/fig.txt"],
            ["README.md", "data/raw.csv"],
            3,
            1,
            True,
            True,
        )

    def test_a_reset_without_naming_the_project_is_refused(self):
        # Act
        response = self._reset(confirm="pr-owner/other")
        # Assert
        assert (
            response.status_code,
            response.json()["code"],
            (self.root / "notes.txt").exists(),
        ) == (400, "hub.confirmation_mismatch", True)

    # -- who may reset ---------------------------------------------------------

    def test_switched_off_the_operation_does_not_exist(self):
        # Act
        with override_settings(SCITEX_HUB_PROJECT_RESET_ENABLED=False):
            response = self._reset(confirm=PROJECT)
        # Assert
        assert (response.status_code, (self.root / "notes.txt").exists()) == (
            404,
            True,
        )

    def test_a_collaborator_who_is_not_the_owner_gets_403(self):
        # Act
        response = self._reset(user=self.writer, confirm=PROJECT)
        # Assert
        assert (
            response.status_code,
            response.json()["code"],
            (self.root / "notes.txt").exists(),
        ) == (403, "hub.owner_only", True)

    def test_staff_who_can_edit_may_reset(self):
        # Act
        response = self._reset(user=self.staff, confirm=PROJECT)
        # Assert
        assert (response.status_code, (self.root / "notes.txt").exists()) == (
            200,
            False,
        )
