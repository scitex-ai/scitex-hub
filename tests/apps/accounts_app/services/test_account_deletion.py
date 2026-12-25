"""Account deletion removes every artifact, is idempotent, and fails loud.

UX audit M11: POST /auth/delete-account/ removed the database rows but left
the workspace directory (data/users/<name>/) and the Gitea user + repos, and
the success message never reached the user. These tests build a user with
real files on disk (temporary data root), API keys, sessions, a project and a
Clew store tenant, and talk to Gitea over real HTTP (_fake_gitea).
"""

from __future__ import annotations

import tempfile
from contextlib import suppress
from importlib import import_module
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from apps.infra.accounts_app.models import AccountDeletion, APIKey
from apps.infra.accounts_app.services.account_deletion import (
    AccountDeletionIncomplete,
    AccountDeletionRefused,
    delete_user_account,
    retry_account_deletion,
)
from apps.infra.gitea_app.models import GitAccount
from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project, ProjectStoreTenant
from apps.infra.project_app.services import project_work

from ._fake_gitea import FakeGitea


def _session_for(user) -> str:
    store = import_module(settings.SESSION_ENGINE).SessionStore()
    store["_auth_user_id"] = str(user.pk)
    store.create()
    return store.session_key


def _session_exists(key: str) -> bool:
    return import_module(settings.SESSION_ENGINE).SessionStore().exists(key)


class DeletionTestBase(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="account-deletion-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.gitea = FakeGitea().__enter__()
        self.addCleanup(self.gitea.__exit__, None, None, None)
        override = override_settings(
            BASE_DIR=self.root,
            MEDIA_ROOT=str(self.root / "media"),
            USER_DATA_ROOT=None,
            GITEA_URL=self.gitea.url,
            GITEA_TOKEN="test-token",
            SCITEX_STORE_PROVISIONER_SECRET="",
        )
        override.enable()
        self.addCleanup(override.disable)

        self.user = User.objects.create_user(
            username="leaver", email="leaver@example.org", password="pw-123456!"
        )
        self.gitea.accounts["leaver"] = 41
        GitAccount.objects.create(user=self.user, account_id=41)
        self.other = User.objects.create_user(username="stayer", password="pw-654321!")
        self.workspace = self.root / "data/users/leaver"
        (self.workspace / "proj/study").mkdir(parents=True, exist_ok=True)
        (self.workspace / "proj/study/data.csv").write_text("a,b\n1,2\n")
        self.media_dir = self.root / "media/users" / str(self.user.pk)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        (self.media_dir / "compiled.pdf").write_bytes(b"%PDF")
        self.container_dir = self.root / "media/user_containers" / str(self.user.pk)
        self.container_dir.mkdir(parents=True, exist_ok=True)
        self.other_workspace = self.root / "data/users/stayer"
        self.other_workspace.mkdir(parents=True, exist_ok=True)
        APIKey.create_key(self.user, "laptop")
        APIKey.create_key(self.other, "theirs")
        (self.project,) = Project.objects.bulk_create(
            [Project(owner=self.user, name="Study", slug="study")]
        )
        # What "Start over" took lies outside the user's own folder.
        self.kept = project_work.folder_of(self.project.pk) / "run" / "files"
        self.kept.mkdir(parents=True)
        (self.kept / "form.pdf").write_bytes(b"%PDF")
        self.sessions = [_session_for(self.user), _session_for(self.user)]
        self.other_session = _session_for(self.other)


class CompletedDeletionTest(DeletionTestBase):
    """One successful deletion; each test checks one artifact."""

    def setUp(self):
        super().setUp()
        self.user_id = self.user.pk
        self.record = delete_user_account(self.user, requested_by=self.user)
        self.record.refresh_from_db()

    def test_user_row_is_gone(self):
        # Arrange
        query = User.objects.filter(pk=self.user_id)
        # Act
        exists = query.exists()
        # Assert
        assert not exists

    def test_workspace_media_and_container_dirs_are_gone(self):
        # Arrange
        dirs = (self.workspace, self.media_dir, self.container_dir)
        # Act
        left = [d for d in dirs if d.exists()]
        # Assert
        assert left == []

    def test_what_start_over_took_from_the_projects_is_gone(self):
        # Arrange
        kept = project_work.folder_of(self.project.pk)
        # Act
        exists = kept.exists()
        # Assert
        assert not exists

    def test_api_keys_are_gone(self):
        # Arrange
        query = APIKey.objects.filter(user_id=self.user_id)
        # Act
        count = query.count()
        # Assert
        assert count == 0

    def test_every_session_of_the_user_is_gone(self):
        # Arrange
        keys = self.sessions
        # Act
        alive = [k for k in keys if _session_exists(k)]
        # Assert
        assert alive == []

    def test_project_rows_are_gone(self):
        # Arrange
        query = Project.objects.filter(pk=self.project.pk)
        # Act
        exists = query.exists()
        # Assert
        assert not exists

    def test_gitea_user_is_purged_with_repositories(self):
        # Arrange
        expected = [("/api/v1/admin/users/leaver", {"purge": ["true"]})]
        # Act
        deletes = self.gitea.deletes()
        # Assert
        assert deletes == expected

    def test_other_users_artifacts_are_untouched(self):
        # Arrange
        other = self.other
        # Act
        state = (
            self.other_workspace.exists(),
            _session_exists(self.other_session),
            APIKey.objects.filter(user=other).exists(),
        )
        # Assert
        assert state == (True, True, True)

    def test_audit_record_lists_every_step_outcome(self):
        # Arrange
        record = self.record
        # Act
        outcomes = {k: v["status"] for k, v in record.steps.items()}
        # Assert
        assert outcomes == {
            "deactivate": "ok",
            "credentials": "ok",
            "sessions": "ok",
            "compute": "ok",
            "gitea": "ok",
            "clew_store": "absent",
            "files": "ok",
            "start_overs": "ok",
            "database": "ok",
            "files_final": "absent",
        }

    def test_audit_record_says_who_and_when(self):
        # Arrange
        record = self.record
        # Act
        who_when = (
            record.status,
            record.username,
            record.requested_by_username,
            record.completed_at is not None,
        )
        # Assert
        assert who_when == ("completed", "leaver", "leaver", True)

    def test_audit_record_counts_removed_rows_by_model(self):
        # Arrange
        rows = self.record.snapshot["database_rows"]
        # Act
        project_rows = rows.get("project_app.Project")
        # Assert
        assert project_rows == 1


class GiteaAlreadyGoneTest(DeletionTestBase):
    def test_missing_gitea_user_is_absent_and_deletion_completes(self):
        # Arrange
        self.gitea.delete_status = 404
        # Act
        record = delete_user_account(self.user)
        # Assert
        assert (record.steps["gitea"]["status"], record.status) == (
            "absent",
            "completed",
        )


class OrgOwnedProjectsRefusedTest(DeletionTestBase):
    def setUp(self):
        super().setUp()
        org = Organization.objects.create(name="Lab", slug="lab")
        Project.objects.bulk_create(
            [Project(owner=self.user, org_owner=org, name="Shared", slug="shared")]
        )

    def test_deletion_is_refused(self):
        # Arrange
        user = self.user

        # Act
        def attempt():
            return delete_user_account(user)

        # Assert
        with pytest.raises(AccountDeletionRefused):
            attempt()

    def test_refusal_changes_nothing(self):
        # Arrange
        with suppress(AccountDeletionRefused):
            delete_user_account(self.user)
        # Act
        self.user.refresh_from_db()
        # Assert
        assert (
            self.user.is_active,
            self.workspace.exists(),
            self.gitea.deletes(),
            AccountDeletion.objects.exists(),
        ) == (True, True, [], False)


class GiteaFailureTest(DeletionTestBase):
    """Gitea answers 500: loud failure, account revoked, name kept reserved."""

    def setUp(self):
        super().setUp()
        self.gitea.delete_status = 500
        try:
            delete_user_account(self.user)
        except AccountDeletionIncomplete as incomplete:
            self.record = incomplete.record
        else:
            self.fail("deletion with Gitea down reported success")
        self.record.refresh_from_db()
        self.user.refresh_from_db()

    def test_record_is_failed_naming_the_gitea_step(self):
        # Arrange
        record = self.record
        # Act
        state = (record.status, record.failed_steps())
        # Assert
        assert state == ("failed", ["gitea"])

    def test_record_keeps_the_gitea_error(self):
        # Arrange
        step = self.record.steps["gitea"]
        # Act
        detail = step["detail"]
        # Assert
        assert "internal error" in detail

    def test_account_is_revoked_even_though_incomplete(self):
        # Arrange
        user = self.user
        # Act
        state = (
            user.is_active,
            user.has_usable_password(),
            APIKey.objects.filter(user=user).exists(),
            any(_session_exists(k) for k in self.sessions),
        )
        # Assert
        assert state == (False, False, False, False)

    def test_user_row_stays_to_reserve_the_username(self):
        # Arrange
        query = User.objects.filter(username="leaver")
        # Act
        exists = query.exists()
        # Assert
        assert exists

    def test_operator_retry_completes_the_same_record(self):
        # Arrange
        self.gitea.delete_status = 204
        # Act
        call_command("purge_deleted_user", "--all-failed", stdout=StringIO())
        # Assert
        self.record.refresh_from_db()
        assert (
            self.record.status,
            self.record.attempts,
            User.objects.filter(username="leaver").exists(),
            AccountDeletion.objects.count(),
        ) == ("completed", 2, False, 1)

    def test_rerunning_the_service_resumes_instead_of_a_second_record(self):
        # Arrange
        self.gitea.delete_status = 204
        # Act
        record = delete_user_account(self.user)
        # Assert
        assert (record.pk, record.status) == (self.record.pk, "completed")

    def test_retry_refuses_when_the_name_was_reregistered(self):
        # Arrange
        User.objects.filter(pk=self.user.pk).delete()
        User.objects.create_user(username="leaver", password="new-owner-pw!")

        # Act
        def attempt():
            return retry_account_deletion(self.record)

        # Assert
        with pytest.raises(AccountDeletionRefused, match="new account"):
            attempt()


class StoreFailureTest(DeletionTestBase):
    """A Clew tenant exists but no provisioner is configured: the step fails."""

    def setUp(self):
        super().setUp()
        self.tenant = ProjectStoreTenant(owner=self.user)
        self.tenant.set_dsn("")
        self.tenant.save()
        with suppress(AccountDeletionIncomplete):
            delete_user_account(self.user)
        self.record = AccountDeletion.objects.get()

    def test_record_names_the_store_step_and_tenant(self):
        # Arrange
        record = self.record
        # Act
        state = (record.failed_steps(), record.snapshot["store_tenant_ids"])
        # Assert
        assert state == (["clew_store"], [str(self.tenant.tenant_id)])

    def test_retry_that_still_fails_exits_nonzero(self):
        # Arrange
        args = ("purge_deleted_user", "leaver")

        # Act
        def attempt():
            call_command(*args, stderr=StringIO())

        # Assert
        with pytest.raises(CommandError):
            attempt()

    def test_retry_does_not_repeat_steps_that_succeeded(self):
        # Arrange
        with suppress(CommandError):
            call_command("purge_deleted_user", "leaver", stderr=StringIO())
        # Act
        self.record.refresh_from_db()
        # Assert
        assert (self.record.attempts, len(self.gitea.deletes())) == (2, 1)


class DeleteAccountViewTest(DeletionTestBase):
    url = "/auth/delete-account/"
    form = {"password": "pw-123456!", "confirm_text": "delete leaver"}

    def test_success_message_reaches_the_landing_page(self):
        # Arrange
        self.client.force_login(self.user)
        # Act
        response = self.client.post(self.url, self.form, follow=True)
        # Assert
        assert "Account @leaver has been permanently deleted." in (
            response.content.decode()
        )

    def test_view_removes_the_workspace(self):
        # Arrange
        self.client.force_login(self.user)
        # Act
        self.client.post(self.url, self.form)
        # Assert
        assert not self.workspace.exists()

    def test_partial_failure_is_shown_not_hidden(self):
        # Arrange
        self.gitea.delete_status = 500
        self.client.force_login(self.user)
        # Act
        response = self.client.post(self.url, self.form, follow=True)
        # Assert
        page = response.content.decode()
        assert ("could not be removed yet" in page, "permanently deleted" in page) == (
            True,
            False,
        )

    def test_modal_post_without_password_lands_on_the_form(self):
        # Arrange
        self.client.force_login(self.user)
        # Act
        response = self.client.post(self.url, {"confirm_text": "delete leaver"})
        # Assert
        assert (
            response.status_code,
            "Invalid password" in response.content.decode(),
            User.objects.get(pk=self.user.pk).is_active,
        ) == (200, False, True)


class PurgeOrphansCommandTest(DeletionTestBase):
    def setUp(self):
        super().setUp()
        self.ghost_dir = self.root / "data/users/ghost"
        self.ghost_dir.mkdir(parents=True, exist_ok=True)
        (self.ghost_dir / "left.txt").write_text("left behind")
        self.ghost_media = self.root / "media/users/987654"
        self.ghost_media.mkdir(parents=True, exist_ok=True)
        AccountDeletion.objects.create(
            user_id=55_555, username="ghost2", source="self", status="completed"
        )
        self.gitea.accounts.update(ghost=51, ghost2=52)
        self.gitea.users = [
            {"login": "root", "is_admin": True},
            {"login": "ghost", "is_admin": False},
            {"login": "ghost2", "is_admin": False},
            {"login": "service-bot", "is_admin": False},
            {"login": "Stayer", "is_admin": False},
        ]

    def _dry_run(self) -> str:
        out = StringIO()
        call_command("purge_orphaned_user_data", "--dry-run", stdout=out)
        return out.getvalue()

    def test_dry_run_counts_each_orphan_kind(self):
        # Arrange
        expected = [
            "orphan_user_dirs: 1",
            "orphan_id_dirs: 1",
            "orphan_gitea_users: 2",
            "gitea_users_without_hub_user_unattributed: 1",
        ]
        # Act
        text = self._dry_run()
        # Assert
        assert [line for line in expected if line not in text] == []

    def test_dry_run_prints_no_names(self):
        # Arrange
        names = ("ghost", "service-bot", "Stayer")
        # Act
        text = self._dry_run()
        # Assert
        assert [n for n in names if n in text] == []

    def test_dry_run_changes_nothing(self):
        # Arrange
        self._dry_run()
        # Act
        state = (
            self.ghost_dir.exists(),
            self.ghost_media.exists(),
            self.gitea.deletes(),
        )
        # Assert
        assert state == (True, True, [])

    def test_purge_removes_orphan_dirs_and_keeps_live_ones(self):
        # Arrange
        dirs = (self.ghost_dir, self.ghost_media, self.workspace, self.other_workspace)
        # Act
        call_command("purge_orphaned_user_data", stdout=StringIO())
        # Assert
        assert [d.exists() for d in dirs] == [False, False, True, True]

    def test_purge_deletes_only_attributable_gitea_users(self):
        # Arrange
        expected = ["/api/v1/admin/users/ghost", "/api/v1/admin/users/ghost2"]
        # Act
        call_command("purge_orphaned_user_data", stdout=StringIO())
        # Assert
        assert sorted(path for path, _ in self.gitea.deletes()) == expected

    def test_purge_is_audited(self):
        # Arrange
        call_command("purge_orphaned_user_data", stdout=StringIO())
        # Act
        statuses = list(
            AccountDeletion.objects.filter(source="operator").values_list(
                "status", flat=True
            )
        )
        # Assert
        assert statuses == ["completed"] * 3
