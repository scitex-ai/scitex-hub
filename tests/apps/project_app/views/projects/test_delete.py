#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deleting a project through /<user>/<slug>/delete/ (the delete page's form).

The view used to redirect to ``project_app:list``, a name no URL carries, so
every confirmed delete raised NoReverseMatch (a 500, and a rollback where
requests are atomic). The working tree also stayed on disk: nothing removed
``data/users/<owner>/proj/<slug>`` when the row went.

Real database, real temporary data root (BASE_DIR); no mocks.
TransactionTestCase, so ``transaction.on_commit`` callbacks run exactly as they
do after a real request commits.
"""

import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from apps.infra.project_app.models import Project

PASSWORD = "TestPass123!"  # pragma: allowlist secret
URL = "/pdel-owner/pdel-proj/delete/"
CONFIRMATION = "pdel-owner/pdel-proj"


class ProjectDeleteViewTest(TransactionTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data_root = Path(self._tmp.name)
        self._override = override_settings(BASE_DIR=str(self.data_root))
        self._override.enable()
        self.owner = User.objects.create_user(username="pdel-owner", password=PASSWORD)
        User.objects.create_user(username="pdel-other", password=PASSWORD)
        self.project = Project.objects.create(
            name="pdel-proj", slug="pdel-proj", owner=self.owner
        )
        self.proj_root = self.data_root / "data" / "users" / "pdel-owner" / "proj"
        self.tree = self.proj_root / "pdel-proj"
        (self.tree / "scripts").mkdir(parents=True, exist_ok=True)
        (self.tree / "scripts" / "main.py").write_text("print('hi')\n")

    def tearDown(self):
        self._override.disable()
        self._tmp.cleanup()

    def _post_as(self, username, confirmation):
        self.client.login(username=username, password=PASSWORD)
        return self.client.post(URL, {"confirmation": confirmation})

    def _row_exists(self):
        return Project.objects.filter(pk=self.project.pk).exists()

    # --- the owner confirms -------------------------------------------------

    def test_owner_delete_redirects_to_owner_profile(self):
        # Arrange
        expected = reverse(
            "project_app:user_profile", kwargs={"username": "pdel-owner"}
        )
        # Act
        response = self._post_as("pdel-owner", CONFIRMATION)
        # Assert
        assert (response.status_code, response["Location"]) == (302, expected)

    def test_owner_delete_redirect_target_page_loads(self):
        # Arrange
        response = self._post_as("pdel-owner", CONFIRMATION)
        # Act
        landing = self.client.get(response["Location"])
        # Assert
        assert landing.status_code == 200

    def test_owner_delete_removes_the_project_row(self):
        # Arrange
        pk = self.project.pk
        # Act
        self._post_as("pdel-owner", CONFIRMATION)
        # Assert
        assert not Project.objects.filter(pk=pk).exists()

    def test_owner_delete_removes_the_working_tree(self):
        # Arrange
        tree = self.tree
        # Act
        self._post_as("pdel-owner", CONFIRMATION)
        # Assert
        assert not tree.exists()

    def test_owner_delete_keeps_the_owner_project_root(self):
        # Arrange
        sibling = self.proj_root / "pdel-sibling"
        sibling.mkdir()
        # Act
        self._post_as("pdel-owner", CONFIRMATION)
        # Assert
        assert sibling.is_dir()

    # --- refusals -----------------------------------------------------------

    def test_somebody_else_posting_is_answered_as_if_there_were_no_project(self):
        # Arrange
        confirmation = CONFIRMATION
        # Act
        response = self._post_as("pdel-other", confirmation)
        # Assert
        assert response.status_code == 404

    def test_non_owner_post_keeps_row_and_files(self):
        # Arrange
        main_py = self.tree / "scripts" / "main.py"
        # Act
        self._post_as("pdel-other", CONFIRMATION)
        # Assert
        assert (self._row_exists(), main_py.is_file()) == (True, True)

    def test_wrong_confirmation_renders_the_delete_page_again(self):
        # Arrange
        wrong = "pdel-owner/other-name"
        # Act
        response = self._post_as("pdel-owner", wrong)
        # Assert
        assert b'name="confirmation"' in response.content

    def test_wrong_confirmation_keeps_row_and_files(self):
        # Arrange
        main_py = self.tree / "scripts" / "main.py"
        # Act
        self._post_as("pdel-owner", "pdel-owner/other-name")
        # Assert
        assert (self._row_exists(), main_py.is_file()) == (True, True)

    def test_home_project_delete_is_refused_without_server_error(self):
        # Arrange
        Project.objects.filter(pk=self.project.pk).update(is_home=True)
        # Act
        response = self._post_as("pdel-owner", CONFIRMATION)
        # Assert
        assert (response.status_code, self._row_exists()) == (302, True)

    # --- the page itself ----------------------------------------------------

    def test_get_renders_the_confirmation_form_for_the_owner(self):
        # Arrange
        self.client.login(username="pdel-owner", password=PASSWORD)
        # Act
        response = self.client.get(URL)
        # Assert
        assert b'name="confirmation"' in response.content


if __name__ == "__main__":
    import os

    import pytest

    pytest.main([os.path.abspath(__file__), "-v"])
