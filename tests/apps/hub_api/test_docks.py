"""/api/v1/hub/docks over real HTTP: which docks this Hub serves or refused."""

from __future__ import annotations

from django.contrib.auth.models import User
from django.test import Client, TestCase

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.hub_api import PLUGIN

API = "/api/v1/hub/docks"
PASSWORD = "TestPass123!"  # pragma: allowlist secret


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


class HubDocksTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="dock-user", password=PASSWORD)

    def setUp(self):
        self.client = Client()
        _row, self.reader = APIKey.create_key(
            self.user, "docks", scopes=["hub:docks:read"]
        )

    def _rows(self):
        return self.client.get(API, {"limit": 200}, **_auth(self.reader)).json()["data"]

    def test_the_hub_dock_is_listed_as_docked(self):
        # Arrange
        expected = {
            "id": "hub",
            "distribution": "scitex-hub",
            "api_version": "1",
            "contract": "1",
            "operation_count": len(PLUGIN.routes),
            "mode": "in_process",
            "state": "docked",
            "refusal_rule": None,
            "refusal_message": None,
        }
        # Act
        rows = self._rows()
        # Assert
        assert rows[0] == expected

    def test_every_row_has_the_dock_fields(self):
        # Arrange
        fields = [
            "api_version",
            "contract",
            "distribution",
            "id",
            "mode",
            "operation_count",
            "refusal_message",
            "refusal_rule",
            "state",
        ]
        # Act
        rows = self._rows()
        # Assert
        assert all(sorted(row) == fields for row in rows)

    def test_dock_ids_are_unique_per_row(self):
        # Arrange
        rows = self._rows()
        # Act
        ids = [row["id"] for row in rows]
        # Assert
        assert len(ids) == len(set(ids))

    def test_only_refused_rows_carry_a_refusal(self):
        # Arrange
        rows = self._rows()
        # Act
        wrong = [
            row["id"]
            for row in rows
            if (row["state"] == "refused") != (row["refusal_message"] is not None)
        ]
        # Assert
        assert wrong == []

    def test_a_token_without_docks_scope_is_refused(self):
        # Arrange
        _row, other = APIKey.create_key(self.user, "u", scopes=["hub:users:read"])
        # Act
        response = self.client.get(API, **_auth(other))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            403,
            "api.insufficient_scope",
        )

    def test_an_anonymous_call_is_a_401_problem(self):
        # Arrange
        url = API
        # Act
        response = self.client.get(url)
        # Assert
        assert (response.status_code, response["Content-Type"]) == (
            401,
            "application/problem+json",
        )
