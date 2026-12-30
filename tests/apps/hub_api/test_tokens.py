"""/api/v1/hub/tokens: a program manages its own API keys without a browser.

Every call goes over HTTP through the Hub's full middleware and URLconf, with
real users and real API keys in the database: no handler is called directly.
"""

from __future__ import annotations

import json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from apps.infra.accounts_app.models.api_key import APIKey

API = "/api/v1/hub/tokens"
PASSWORD = "TestPass123!"  # pragma: allowlist secret


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


class HubTokensTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(username="tok-alice", password=PASSWORD)
        cls.bob = User.objects.create_user(username="tok-bob", password=PASSWORD)

    def setUp(self):
        self.client = Client()
        _row, self.manager = APIKey.create_key(
            self.alice, "manager", scopes=["hub:tokens:write", "*:read"]
        )
        _row, self.reader = APIKey.create_key(self.alice, "reader", scopes=["*:read"])

    def _post(self, url, data, raw, key="k-1"):
        headers = _auth(raw)
        if key:
            headers["HTTP_IDEMPOTENCY_KEY"] = key
        return self.client.post(
            url, json.dumps(data), content_type="application/json", **headers
        )

    def test_a_token_mints_a_narrower_token_that_works(self):
        # Arrange
        body = {"name": "ci", "scopes": ["hub:users:read"]}
        # Act
        response = self._post(API, body, self.manager)
        data = response.json()["data"]
        me = self.client.get("/api/v1/hub/users/me", **_auth(data["token"]))
        # Assert
        assert (
            response.status_code,
            response["Location"],
            data["scopes"],
            data["status"],
            me.status_code,
        ) == (201, f"{API}/{data['id']}", ["hub:users:read"], "active", 200)

    def test_a_token_cannot_mint_beyond_its_own_grant(self):
        # Arrange
        body = {"name": "escalate", "scopes": ["*"]}
        # Act
        response = self._post(API, body, self.manager)
        # Assert
        assert (
            response.status_code,
            response["Content-Type"],
            response.json()["code"],
            APIKey.objects.filter(name="escalate").exists(),
        ) == (403, "application/problem+json", "hub.scope_not_granted", False)

    def test_a_legacy_scope_name_is_refused_on_mint(self):
        # Arrange
        body = {"name": "old", "scopes": ["project:write"]}
        # Act
        response = self._post(API, body, self.manager)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "hub.invalid_scope",
        )

    def test_omitted_scopes_default_to_read_everything(self):
        # Arrange
        body = {"name": "default"}
        # Act
        response = self._post(API, body, self.manager)
        # Assert
        assert response.json()["data"]["scopes"] == ["*:read"]

    def test_a_read_only_token_cannot_mint(self):
        # Arrange
        body = {"name": "nope"}
        # Act
        response = self._post(API, body, self.reader)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            403,
            "api.insufficient_scope",
        )

    def test_a_write_without_an_idempotency_key_is_refused(self):
        # Arrange
        body = {"name": "no-key"}
        # Act
        response = self._post(API, body, self.manager, key=None)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "api.idempotency_key_required",
        )

    def test_a_replay_returns_the_answer_without_the_secret(self):
        # Arrange
        body = {"name": "replayed"}
        first = self._post(API, body, self.manager, key="same")
        # Act
        second = self._post(API, body, self.manager, key="same")
        replay = second.json()["data"]
        # Assert
        assert (
            first.json()["data"]["token"].startswith("scitex_"),
            second["Idempotent-Replayed"],
            replay["id"] == first.json()["data"]["id"],
            replay["token"],
            replay["token_redacted"],
            APIKey.objects.filter(name="replayed").count(),
        ) == (True, "true", True, None, True, 1)

    def test_an_expiry_in_the_past_is_refused(self):
        # Arrange
        body = {"name": "late", "expires_at": "2001-01-01T00:00:00Z"}
        # Act
        response = self._post(API, body, self.manager)
        # Assert
        assert response.json()["code"] == "hub.invalid_expiry"

    def test_the_list_shows_only_the_callers_tokens_without_secrets(self):
        # Arrange
        APIKey.create_key(self.bob, "bobs", scopes=["*"])
        # Act
        response = self.client.get(API, **_auth(self.reader))
        body = response.json()
        # Assert
        assert (
            sorted(t["name"] for t in body["data"]),
            any("token" in t for t in body["data"]),
            body["has_more"],
            "X-Request-Id" in response,
        ) == (["manager", "reader"], False, False, True)

    def test_another_users_token_is_not_found(self):
        # Arrange
        bobs, _raw = APIKey.create_key(self.bob, "bobs", scopes=["*"])
        # Act
        response = self.client.get(f"{API}/{bobs.key_prefix}", **_auth(self.reader))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            404,
            "api.not_found",
        )

    def test_a_revoked_token_stops_working(self):
        # Arrange
        target, raw = APIKey.create_key(self.alice, "doomed", scopes=["*:read"])
        # Act
        response = self.client.delete(
            f"{API}/{target.key_prefix}",
            HTTP_IDEMPOTENCY_KEY="rv-1",
            **_auth(self.manager),
        )
        after = self.client.get(API, **_auth(raw))
        # Assert
        assert (response.status_code, after.status_code) == (204, 401)

    def test_rotation_replaces_the_secret_and_keeps_the_grant(self):
        # Arrange
        target, old = APIKey.create_key(self.alice, "rotating", scopes=["*:read"])
        # Act
        response = self._post(f"{API}/{target.key_prefix}/rotate", {}, self.manager)
        data = response.json()["data"]
        with_old = self.client.get(API, **_auth(old))
        with_new = self.client.get(API, **_auth(data["token"]))
        # Assert
        assert (
            response.status_code,
            data["name"],
            data["scopes"],
            data["id"] != target.key_prefix,
            with_old.status_code,
            with_new.status_code,
        ) == (200, "rotating", ["*:read"], True, 401, 200)

    def test_a_token_rotates_itself(self):
        # Arrange
        row = APIKey.objects.get(name="manager")
        # Act
        response = self._post(f"{API}/{row.key_prefix}/rotate", {}, self.manager)
        # Assert
        assert (
            response.status_code,
            self.client.get(API, **_auth(self.manager)).status_code,
        ) == (
            200,
            401,
        )

    def test_a_legacy_scoped_key_rotates_only_under_full_access(self):
        # Arrange
        legacy, _raw = APIKey.create_key(self.alice, "legacy-mcp", scopes=["mcp"])
        # Act
        response = self._post(f"{API}/{legacy.key_prefix}/rotate", {}, self.manager)
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            403,
            "hub.scope_not_granted",
        )

    def test_a_browser_session_manages_tokens_with_full_access(self):
        # Arrange
        self.client.force_login(self.alice)
        # Act
        response = self.client.post(
            API,
            json.dumps({"name": "from-ui", "scopes": ["*"]}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="ui-1",
        )
        # Assert
        assert (response.status_code, response.json()["data"]["scopes"]) == (201, ["*"])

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


class LegacyTokenRoutesTest(TestCase):
    """The legacy routes keep working and point at their v1 replacement."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="tok-legacy", password=PASSWORD)

    def test_the_legacy_list_carries_deprecation_and_a_link_to_v1(self):
        # Arrange
        _row, raw = APIKey.create_key(self.user, "cli", scopes=["*"])
        # Act
        response = Client().get("/api/me/tokens/", **_auth(raw))
        # Assert
        assert (
            response.status_code,
            "Deprecation" in response,
            "/api/v1/hub/tokens" in response.get("Link", ""),
        ) == (200, True, True)

    def test_the_password_mint_accepts_v1_scopes(self):
        # Arrange
        body = {
            "username": "tok-legacy",
            "password": PASSWORD,
            "scopes": ["hub:projects:write", "hub:tokens:write", "*:read"],
        }
        # Act
        response = Client().post(
            "/api/me/token/", json.dumps(body), content_type="application/json"
        )
        # Assert
        assert (response.status_code, sorted(response.json()["scopes"])) == (
            201,
            ["*:read", "hub:projects:write", "hub:tokens:write"],
        )

    def test_the_password_mint_still_refuses_full_access(self):
        # Arrange
        body = {"username": "tok-legacy", "password": PASSWORD, "scopes": ["*"]}
        # Act
        response = Client().post(
            "/api/me/token/", json.dumps(body), content_type="application/json"
        )
        # Assert
        assert response.status_code == 400
