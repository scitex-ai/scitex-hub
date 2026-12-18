"""Provisioning never recreates ``data/users/<name>`` for a gone user."""

from __future__ import annotations

import contextlib

import pytest
from django.contrib.auth.models import User

from apps.infra.accounts_app.models import AccountDeletion
from apps.infra.accounts_app.services.account_deletion import delete_user_account
from apps.infra.accounts_app.services.home_guard import (
    HomeProvisioningRefused,
    assert_home_provisionable,
)
from apps.infra.accounts_app.services.unix_user import ensure_user_data_dir
from apps.infra.project_app.models import Project
from apps.infra.project_app.signals.project_initialization import (
    _clone_gitea_repo_to_data_dir,
)
from apps.workspace.console_app.views.terminal.workspace import (
    ensure_workspace_sync,
)

from .test_account_deletion import DeletionTestBase


def _provision(home, name):
    with contextlib.suppress(HomeProvisioningRefused):
        ensure_workspace_sync(home, name, "default")


def _mark_deletion(user, status):
    AccountDeletion.objects.create(
        user_id=user.pk,
        username=user.username,
        source=AccountDeletion.Source.SELF,
        status=status,
    )


class DeletedUserHomeTest(DeletionTestBase):
    """After the delete flow completes, provisioning must not bring the home back."""

    def setUp(self):
        super().setUp()
        delete_user_account(self.user, requested_by=self.user)

    def test_workspace_provisioning_does_not_create_home(self):
        # Arrange
        home = self.workspace
        # Act
        _provision(home, "leaver")
        # Assert
        assert not home.exists()

    def test_workspace_provisioning_raises(self):
        # Arrange
        home = self.workspace
        # Act
        with pytest.raises(HomeProvisioningRefused):
            # Assert
            ensure_workspace_sync(home, "leaver", "default")

    def test_a_new_account_reusing_the_name_gets_its_home(self):
        # Arrange
        User.objects.create_user(
            username="leaver", password="x"
        )  # pragma: allowlist secret
        home = self.workspace
        # Act
        ensure_workspace_sync(home, "leaver", "default")
        # Assert
        assert (home / "proj" / "default").is_dir()

    def test_project_clone_does_not_create_home(self):
        # Arrange
        project = Project(slug="study", name="Study")
        project.owner = User(username="leaver")
        # Act
        _clone_gitea_repo_to_data_dir(project)
        # Assert
        assert not self.workspace.exists()


class HomeGuardTest(DeletionTestBase):
    def test_active_user_workspace_is_provisioned(self):
        # Arrange
        home = self.root / "provisioned" / "stayer"
        # Act
        ensure_workspace_sync(home, "stayer", "default")
        # Assert
        assert (home / "proj" / "default").is_dir()

    def test_unknown_user_workspace_is_not_created(self):
        # Arrange
        home = self.root / "provisioned" / "nobody-here"
        # Act
        _provision(home, "nobody-here")
        # Assert
        assert not home.exists()

    def test_inactive_user_workspace_is_not_created(self):
        # Arrange
        self.other.is_active = False
        self.other.save()
        home = self.root / "provisioned" / "stayer"
        # Act
        _provision(home, "stayer")
        # Assert
        assert not home.exists()

    def test_pending_deletion_record_blocks_existing_user(self):
        # Arrange
        _mark_deletion(self.other, AccountDeletion.Status.PENDING)
        # Act
        with pytest.raises(HomeProvisioningRefused):
            # Assert
            assert_home_provisionable("stayer")

    def test_ensure_user_data_dir_skips_user_with_deletion_record(self):
        # Arrange
        _mark_deletion(self.other, AccountDeletion.Status.COMPLETED)
        shutil_target = self.other_workspace
        shutil_target.rmdir()
        # Act
        ensure_user_data_dir(self.other)
        # Assert
        assert not shutil_target.exists()

    def test_ensure_user_data_dir_creates_for_active_user(self):
        # Arrange
        self.other_workspace.rmdir()
        # Act
        ensure_user_data_dir(self.other)
        # Assert
        assert self.other_workspace.is_dir()
