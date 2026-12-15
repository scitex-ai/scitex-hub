"""/api/v1/hub/events: a program records and reads back its own events.

Every call goes over HTTP through the Hub's full middleware and URLconf, with
real users and real API keys in the database: no handler is called directly.
"""

from __future__ import annotations

import json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.integrations_app.models import Event

API = "/api/v1/hub/events"
PASSWORD = "TestPass123!"  # pragma: allowlist secret


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


class HubEventsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(username="evt-alice", password=PASSWORD)
        cls.bob = User.objects.create_user(username="evt-bob", password=PASSWORD)

    def setUp(self):
        self.client = Client()
        _row, self.writer = APIKey.create_key(
            self.alice, "writer", scopes=["hub:events:write"]
        )
        _row, self.reader = APIKey.create_key(
            self.alice, "reader", scopes=["hub:events:read"]
        )

    def _post(self, data, raw, key="e-1"):
        return self.client.post(
            API,
            json.dumps(data),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
            **_auth(raw),
        )

    def _event(self, user, **fields):
        values = {"type": "test_complete", "project": "p", "status": "success"}
        values.update(fields)
        return Event.objects.create(user=user, **values)

    def test_create_answers_201_with_the_event(self):
        # Arrange
        body = {
            "type": "test_complete",
            "project": "figrecipe",
            "status": "success",
            "payload": {"passed": 12},
            "source": "hpc",
        }
        # Act
        response = self._post(body, self.writer)
        data = response.json()["data"]
        # Assert
        assert (
            response.status_code,
            response["Location"],
            sorted(data),
            (data["type"], data["project"], data["status"], data["source"]),
            data["payload"],
            data["created_at"].endswith("Z"),
        ) == (
            201,
            f"{API}/{data['id']}",
            [
                "created_at",
                "id",
                "payload",
                "project",
                "source",
                "status",
                "type",
            ],
            ("test_complete", "figrecipe", "success", "hpc"),
            {"passed": 12},
            True,
        )

    def test_create_fills_the_legacy_defaults(self):
        # Arrange
        body = {"type": "ping"}
        # Act
        data = self._post(body, self.writer).json()["data"]
        # Assert
        assert (data["project"], data["status"], data["payload"], data["source"]) == (
            "",
            "unknown",
            {},
            "local",
        )

    def test_create_without_a_type_is_refused(self):
        # Arrange
        body = {"project": "p"}
        # Act
        response = self._post(body, self.writer)
        # Assert
        assert (response.status_code, response["Content-Type"]) == (
            400,
            "application/problem+json",
        )

    def test_a_non_object_payload_is_refused(self):
        # Arrange
        body = {"type": "ping", "payload": [1, 2]}
        # Act
        response = self._post(body, self.writer)
        # Assert
        assert (response.status_code, Event.objects.count()) == (400, 0)

    def test_a_too_long_status_is_refused(self):
        # Arrange
        body = {"type": "ping", "status": "x" * 21}
        # Act
        response = self._post(body, self.writer)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "api.invalid_parameter",
        )

    def test_a_read_only_token_cannot_create(self):
        # Arrange
        body = {"type": "ping"}
        # Act
        response = self._post(body, self.reader)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            403,
            "api.insufficient_scope",
        )

    def test_a_token_without_events_scope_cannot_list(self):
        # Arrange
        _row, other = APIKey.create_key(self.alice, "u", scopes=["hub:users:read"])
        # Act
        response = self.client.get(API, **_auth(other))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            403,
            "api.insufficient_scope",
        )

    def test_the_list_shows_only_the_callers_events(self):
        # Arrange
        self._event(self.alice, project="mine")
        self._event(self.bob, project="theirs")
        # Act
        body = self.client.get(API, **_auth(self.reader)).json()
        # Assert
        assert ([e["project"] for e in body["data"]], body["has_more"]) == (
            ["mine"],
            False,
        )

    def test_the_list_filters_by_type_project_and_status(self):
        # Arrange
        self._event(self.alice, type="build", project="a", status="success")
        self._event(self.alice, type="build", project="a", status="failure")
        self._event(self.alice, type="build", project="b", status="success")
        self._event(self.alice, type="test", project="a", status="success")
        # Act
        body = self.client.get(
            API,
            {"type": "build", "project": "a", "status": "success"},
            **_auth(self.reader),
        ).json()
        # Assert
        assert [(e["type"], e["project"], e["status"]) for e in body["data"]] == [
            ("build", "a", "success")
        ]

    def test_an_undeclared_filter_is_refused(self):
        # Arrange
        params = {"source": "hpc"}
        # Act
        response = self.client.get(API, params, **_auth(self.reader))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "api.unknown_parameter",
        )

    def test_the_list_pages_newest_first(self):
        # Arrange
        for n in range(3):
            self._event(self.alice, project=f"p{n}")
        # Act
        body = self.client.get(API, {"limit": 2}, **_auth(self.reader)).json()
        # Assert
        assert ([e["project"] for e in body["data"]], body["has_more"]) == (
            ["p2", "p1"],
            True,
        )

    def test_get_returns_the_callers_own_event(self):
        # Arrange
        event = self._event(self.alice, payload={"k": "v"})
        # Act
        response = self.client.get(f"{API}/{event.pk}", **_auth(self.reader))
        # Assert
        assert (response.status_code, response.json()["data"]["id"]) == (
            200,
            str(event.pk),
        )

    def test_another_users_event_is_not_found(self):
        # Arrange
        theirs = self._event(self.bob)
        # Act
        response = self.client.get(f"{API}/{theirs.pk}", **_auth(self.reader))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.not_found",
        )

    def test_a_non_numeric_event_id_is_not_found(self):
        # Arrange
        url = f"{API}/not-a-number"
        # Act
        response = self.client.get(url, **_auth(self.reader))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.not_found",
        )

    def test_an_anonymous_call_is_a_401_problem(self):
        # Arrange
        url = API
        # Act
        response = self.client.get(url)
        # Assert
        assert (
            response.status_code,
            response["Content-Type"],
            response["WWW-Authenticate"].startswith("Bearer"),
        ) == (401, "application/problem+json", True)


class LegacyEventRoutesTest(TestCase):
    """The legacy routes keep working and point at their v1 replacement."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="evt-legacy", password=PASSWORD)

    def test_the_legacy_list_carries_a_link_to_v1(self):
        # Arrange
        _row, raw = APIKey.create_key(self.user, "cli", scopes=["*"])
        Event.objects.create(user=self.user, type="t", project="p", status="success")
        # Act
        response = Client().get("/api/events/list/", **_auth(raw))
        # Assert
        assert (
            response.status_code,
            response.json()["count"],
            "Deprecation" in response,
            "</api/v1/hub/events>" in response.get("Link", ""),
        ) == (200, 1, True, True)

    def test_an_event_posted_on_the_legacy_route_is_listed_on_v1(self):
        # Arrange
        _row, raw = APIKey.create_key(self.user, "cli", scopes=["*"])
        Client().post(
            "/api/events/",
            json.dumps({"type": "legacy", "project": "p"}),
            content_type="application/json",
            **_auth(raw),
        )
        # Act
        body = Client().get(API, **_auth(raw)).json()
        # Assert
        assert [e["type"] for e in body["data"]] == ["legacy"]
