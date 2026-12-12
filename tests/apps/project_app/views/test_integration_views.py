#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for apps/infra/project_app/views/integration_views.py.

repository_maintenance redirected a visitor who is not the owner to
``project_app:list``, a name no URL carries, so the refusal was a 500.
Real database; no mocks.
"""

from django.contrib.auth.models import User
from django.test import TestCase

PASSWORD = "TestPass123!"  # pragma: allowlist secret


class RepositoryMaintenanceRefusalTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user(username="rm-owner", password=PASSWORD)
        User.objects.create_user(username="rm-visitor", password=PASSWORD)

    def test_visitor_is_redirected_to_their_own_profile(self):
        # Arrange
        self.client.login(username="rm-visitor", password=PASSWORD)
        # Act
        response = self.client.get("/rm-owner/settings/repositories/")
        # Assert
        assert (response.status_code, response["Location"]) == (302, "/rm-visitor/")


if __name__ == "__main__":
    import os

    import pytest

    pytest.main([os.path.abspath(__file__), "-v"])
