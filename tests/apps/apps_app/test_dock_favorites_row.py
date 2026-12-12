"""The dock's favorites row (operator 2026-12-12: "2 rows x 4 cols").

Pinning an app (the launcher's favorite flag, saved server-side) puts it in a
top row of the dock, at most four, in the order they were pinned. Without
favorites the dock stays the one-row dock. Exactly one dock item is active
across both rows.

Real client, real ORM, real templates; no mocks.
"""

import json
import re

from django.contrib.auth.models import User
from django.test import TestCase

from apps.infra.workspace_app.site_dock import dock_rows
from apps.workspace.apps_app.services.launcher_dock import (
    DOCK_CAPACITY,
    DOCK_FAVORITES_CAPACITY,
)

PAGE = "/apps/public-projects/"


def _favorite(client, name, favorite=True):
    return client.post(
        f"/apps/store/api/{name}/launcher-display/",
        data=json.dumps({"favorite": favorite}),
        content_type="application/json",
    )


def _dock_html(response) -> str:
    html = response.content.decode("utf-8")
    start = html.index('<nav class="site-dock ')
    return html[start : html.index("</nav>", start)]


class DockFavoritesRowTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="dock-favorites-owner",
            password="TestPass123!",  # pragma: allowlist secret
        )

    def setUp(self):
        self.client.force_login(self.user)
        home = self.client.get("/apps/")
        # Catalogue apps a user can pin (link tiles and planned apps cannot).
        self.pinnable = [
            cell["name"]
            for group in home.context["groups"]
            for cell in group["cells"]
            if not cell.get("is_slot")
            and not cell.get("is_planned")
            and not cell.get("is_link")
            and not cell.get("is_add_slot")
        ]

    def test_the_dock_apps_row_holds_four_apps(self):
        # Arrange
        columns = 4
        # Act
        capacity = DOCK_CAPACITY
        # Assert
        assert capacity == columns

    def test_the_favorites_row_holds_four_apps(self):
        # Arrange
        columns = 4
        # Act
        capacity = DOCK_FAVORITES_CAPACITY
        # Assert
        assert capacity == columns

    def test_without_favorites_the_dock_is_one_app_row(self):
        # Arrange
        url = PAGE
        # Act
        dock = _dock_html(self.client.get(url))
        # Assert
        assert "site-dock--two-rows" not in dock

    def test_without_favorites_the_favorites_row_is_hidden(self):
        # Arrange
        url = PAGE
        # Act
        dock = _dock_html(self.client.get(url))
        # Assert
        assert re.search(r"data-dock-favorites[^>]*\bhidden\b", dock)

    def test_a_pinned_app_makes_the_dock_two_rows(self):
        # Arrange
        _favorite(self.client, self.pinnable[0])
        # Act
        dock = _dock_html(self.client.get(PAGE))
        # Assert
        assert "site-dock--two-rows" in dock

    def test_a_pinned_app_appears_in_the_top_row(self):
        # Arrange
        name = self.pinnable[0]
        _favorite(self.client, name)
        # Act
        dock = _dock_html(self.client.get(PAGE))
        # Assert
        assert re.findall(r'data-dock-favorite="([^"]+)"', dock) == [name]

    def test_the_top_row_shows_the_first_four_favorites_in_order(self):
        # Arrange
        names = self.pinnable[: DOCK_FAVORITES_CAPACITY + 2]
        for name in names:
            _favorite(self.client, name)
        # Act
        favorites, _apps = dock_rows(PAGE, self.user)
        # Assert
        assert [item.key for item in favorites] == names[:DOCK_FAVORITES_CAPACITY]

    def test_unpinning_removes_the_app_from_the_top_row(self):
        # Arrange
        name = self.pinnable[0]
        _favorite(self.client, name)
        # Act
        _favorite(self.client, name, favorite=False)
        # Assert
        assert dock_rows(PAGE, self.user)[0] == []

    def test_inside_a_pinned_app_only_its_favorite_is_active(self):
        # Arrange
        name = self.pinnable[0]
        _favorite(self.client, name)
        url = dock_rows(PAGE, self.user)[0][0].url
        # Act
        favorites, apps = dock_rows(url, self.user)
        # Assert
        assert [item.key for item in favorites + apps if item.active] == [name]

    def test_favorites_are_per_user(self):
        # Arrange
        _favorite(self.client, self.pinnable[0])
        other = User.objects.create_user(
            username="dock-favorites-other",
            password="TestPass123!",  # pragma: allowlist secret
        )
        # Act
        favorites, _apps = dock_rows(PAGE, other)
        # Assert
        assert favorites == []
