#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/security/test_private_file_page_404.py
"""A file page of a project the visitor may not read is a 404 at the first hop.

It used to redirect to the project page (which then 404s), so the first
response told a stranger the project exists. Real URLconf and middleware, a
real file on disk. One assertion per test (STX-TQ007).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.project_filesystem import (
    get_project_filesystem_manager,
)

pytestmark = [pytest.mark.security]

#: One owner per test process (pytest-xdist workers create files on disk).
OWNER = f"private-blob-owner-{os.getpid()}"
SLUG = "secret-study"
FILE = "README.md"


@override_settings(ALLOWED_HOSTS=["testserver"])
class PrivateFilePageTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, "root", "/nonexistent"), ignore_errors=True)
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username=OWNER, password="x-owner-pw")
        cls.stranger = User.objects.create_user(
            username=f"{OWNER}-stranger", password="x-stranger-pw"
        )
        cls.root = Path(get_project_filesystem_manager(cls.owner).base_path) / SLUG
        shutil.rmtree(cls.root, ignore_errors=True)
        cls.root.mkdir(parents=True)
        (cls.root / FILE).write_text("private notes\n")
        Project.objects.create(
            owner=cls.owner,
            name=SLUG,
            slug=SLUG,
            visibility="private",
            local_path=str(cls.root),
        )

    def _get(self, user=None, query=""):
        client = Client()
        if user is not None:
            client.force_login(user)
        return client.get(f"/{OWNER}/{SLUG}/blob/{FILE}{query}")

    def test_signed_out_visitor_gets_404_for_the_raw_file(self):
        # Arrange
        # Act
        response = self._get(query="?mode=raw")
        # Assert
        assert response.status_code == 404

    def test_signed_out_visitor_gets_404_for_the_repository_view(self):
        # Arrange
        # Act
        response = self._get(query="?view=repository")
        # Assert
        assert response.status_code == 404

    def test_signed_in_stranger_gets_404_for_the_raw_file(self):
        # Arrange
        # Act
        response = self._get(self.stranger, "?mode=raw")
        # Assert
        assert response.status_code == 404

    def test_owner_still_reads_the_raw_file(self):
        # Arrange (positive control)
        # Act
        response = self._get(self.owner, "?mode=raw")
        # Assert
        assert response.status_code == 200


# EOF
