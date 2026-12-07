"""Deleting an account removes the home folder, and only that folder.

``data/users/<username>`` must be gone after the delete flow even when the
tree holds read-only directories or something recreates it while the user row
is deleted; a symlinked home or a path outside the users root is refused and
never followed.
"""

from __future__ import annotations

import os

import pytest
from django.contrib.auth.models import User
from django.db.models.signals import post_delete

from apps.infra.accounts_app.models import AccountDeletion
from apps.infra.accounts_app.services.account_deletion import (
    AccountDeletionIncomplete,
    delete_user_account,
)
from apps.infra.accounts_app.services.account_deletion._artifacts import (
    remove_tree_within,
)

from .test_account_deletion import DeletionTestBase


class HomeFolderRemovalTest(DeletionTestBase):
    def test_home_folder_is_gone_after_delete(self):
        # Arrange
        home = self.workspace
        # Act
        delete_user_account(self.user, requested_by=self.user)
        # Assert
        assert not home.exists()

    def test_other_users_home_is_untouched(self):
        # Arrange
        (self.other_workspace / "keep.txt").write_text("x")
        # Act
        delete_user_account(self.user, requested_by=self.user)
        # Assert
        assert (self.other_workspace / "keep.txt").read_text() == "x"

    def test_read_only_directory_inside_home_does_not_block_removal(self):
        # Arrange
        locked = self.workspace / "proj/study/locked"
        locked.mkdir()
        (locked / "f.txt").write_text("x")
        os.chmod(locked, 0o555)
        # Act
        delete_user_account(self.user, requested_by=self.user)
        # Assert
        assert not self.workspace.exists()

    def test_folder_recreated_while_deleting_the_row_is_removed(self):
        # Arrange
        home = self.workspace

        def recreate(sender, instance, **kwargs):
            home.mkdir(parents=True, exist_ok=True)

        post_delete.connect(recreate, sender=User, weak=False, dispatch_uid="t-recreate")
        self.addCleanup(post_delete.disconnect, dispatch_uid="t-recreate", sender=User)
        # Act
        delete_user_account(self.user, requested_by=self.user)
        # Assert
        assert not home.exists()

    def test_symlinked_home_is_refused_and_its_target_survives(self):
        # Arrange
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "precious.txt").write_text("keep")
        link = self.root / "data/users/linked"
        link.symlink_to(outside, target_is_directory=True)
        linked = User.objects.create_user(username="linked", password="pw-123456!")
        # Act
        with pytest.raises(AccountDeletionIncomplete):
            delete_user_account(linked, requested_by=linked)
        # Assert
        record = AccountDeletion.objects.get(username="linked")
        assert (record.steps["files"]["status"], (outside / "precious.txt").read_text()) == (
            "failed",
            "keep",
        )


class TestRemoveTreeWithin:
    def test_path_outside_root_is_refused_and_untouched(self, tmp_path):
        # Arrange
        root = tmp_path / "users"
        root.mkdir()
        outside = tmp_path / "elsewhere"
        outside.mkdir()
        # Act
        with pytest.raises(ValueError):
            remove_tree_within(root, outside)
        # Assert
        assert outside.exists()

    def test_traversal_segment_is_refused(self, tmp_path):
        # Arrange
        root = tmp_path / "users"
        (root / "bob").mkdir(parents=True)
        victim = tmp_path / "victim"
        victim.mkdir()
        # Act
        with pytest.raises(ValueError):
            remove_tree_within(root, root / ".." / "victim")
        # Assert
        assert victim.exists()

    def test_the_root_itself_is_never_removed(self, tmp_path):
        # Arrange
        root = tmp_path / "users"
        root.mkdir()
        # Act
        with pytest.raises(ValueError):
            remove_tree_within(root, root)
        # Assert
        assert root.exists()
