#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A deleted project's working tree is removed after commit, and only then.

Covers every path that deletes a Project row (the delete page, the settings
page, the hub API, cascades), because the removal hangs off post_delete.
Real database, real temporary data root (BASE_DIR); no mocks.
"""

import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.db import transaction
from django.test import TransactionTestCase, override_settings

from apps.infra.project_app.models import Project


class _Rollback(Exception):
    pass


class ProjectWorkingTreeRemovalTest(TransactionTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data_root = Path(self._tmp.name)
        self._override = override_settings(BASE_DIR=str(self.data_root))
        self._override.enable()

    def tearDown(self):
        self._override.disable()
        self._tmp.cleanup()

    def _project_with_tree(self, username, slug="pf-proj"):
        owner = User.objects.create_user(username=username, password="pw-12345678")
        project = Project.objects.create(name=slug, slug=slug, owner=owner)
        tree = self.data_root / "data" / "users" / username / "proj" / slug
        tree.mkdir(parents=True, exist_ok=True)
        (tree / "README.md").write_text("# kept until commit\n")
        return project, tree

    def test_committed_delete_removes_the_working_tree(self):
        # Arrange
        project, tree = self._project_with_tree("pf-commit")
        # Act
        project.delete()
        # Assert
        assert not tree.exists()

    def test_rolled_back_delete_keeps_the_working_tree(self):
        # Arrange
        project, tree = self._project_with_tree("pf-rollback")
        # Act
        try:
            with transaction.atomic():
                project.delete()
                raise _Rollback
        except _Rollback:
            pass
        # Assert
        assert (tree / "README.md").is_file()

    def test_tree_stays_until_the_transaction_commits(self):
        # Arrange
        project, tree = self._project_with_tree("pf-pending")
        # Act
        with transaction.atomic():
            project.delete()
            present_inside_transaction = tree.is_dir()
        # Assert
        assert present_inside_transaction

    def test_owner_name_outside_the_users_root_is_refused(self):
        # Arrange: "..": data/users/../proj/<slug> would be data/proj/<slug>
        project, _ = self._project_with_tree("pf-dots")
        User.objects.filter(pk=project.owner_id).update(username="..")
        project.refresh_from_db()
        project.owner.refresh_from_db()
        escaped = self.data_root / "data" / "proj" / "pf-proj"
        escaped.mkdir(parents=True)
        # Act
        project.delete()
        # Assert
        assert escaped.is_dir()

    def test_other_users_project_with_the_same_slug_is_kept(self):
        # Arrange
        project, _ = self._project_with_tree("pf-alice", slug="same")
        _, bobs_tree = self._project_with_tree("pf-bob", slug="same")
        # Act
        project.delete()
        # Assert
        assert (bobs_tree / "README.md").is_file()


if __name__ == "__main__":
    import os

    import pytest

    pytest.main([os.path.abspath(__file__), "-v"])
