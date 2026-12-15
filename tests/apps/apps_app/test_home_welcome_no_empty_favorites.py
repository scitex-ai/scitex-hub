#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Home for a new account shows the welcome, not an empty favorites screen.

Operator onboarding review (2026-12-05, phone): under the welcome card sat a
screen-tall empty gap with "No favorites yet". While the welcome is shown, an
empty favorites page is left out; favorites a user has are always shown.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from apps.infra.project_app.models import Project
from apps.workspace.apps_app.services.launcher_display import save_favorite


def _new_user(username):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="TestPass123!",  # pragma: allowlist secret
    )


class HomeFavoritesTest(TestCase):
    def test_a_new_account_gets_no_empty_favorites_block(self):
        # Arrange
        self.client.force_login(_new_user("fav-new"))
        # Act
        html = self.client.get("/").content.decode()
        # Assert
        assert "launcher-favorites-empty" not in html

    def test_a_new_account_gets_no_favorites_page_at_all(self):
        # Arrange
        self.client.force_login(_new_user("fav-new-page"))
        # Act
        html = self.client.get("/").content.decode()
        # Assert
        assert 'data-launcher-fixed-page="favorites"' not in html

    def test_a_new_account_with_favorites_still_sees_them(self):
        # Arrange
        user = _new_user("fav-kept")
        self.client.force_login(user)
        first_tile = self.client.get("/").context["tiles"][0]["name"]
        save_favorite(user, first_tile, True)
        # Act
        html = self.client.get("/").content.decode()
        # Assert
        assert "launcher-favorites-grid" in html

    def test_a_user_who_chose_a_project_keeps_the_empty_favorites_hint(self):
        # Arrange
        user = _new_user("fav-chosen")
        project = Project.objects.create(name="Paper", slug="paper", owner=user)
        user.profile.last_active_repository = project
        user.profile.save(update_fields=["last_active_repository"])
        self.client.force_login(user)
        # Act
        html = self.client.get("/").content.decode()
        # Assert
        assert "launcher-favorites-empty" in html


# EOF
