"""/api/v1/hub/users over real HTTP: me, another account's card, and lookup."""

from __future__ import annotations

from django.contrib.auth.models import User
from django.test import Client, TestCase

from apps.infra.accounts_app.models import UserProfile
from apps.infra.accounts_app.models.api_key import APIKey

API = "/api/v1/hub/users"
PASSWORD = "TestPass123!"  # pragma: allowlist secret


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


class HubUsersTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(
            username="usr-alice", password=PASSWORD, email="alice@example.org"
        )
        cls.bob = User.objects.create_user(
            username="usr-bob", password=PASSWORD, email="bob@example.org"
        )

    def setUp(self):
        self.client = Client()
        self.key, self.raw = APIKey.create_key(
            self.alice, "s", scopes=["hub:users:read"]
        )

    def test_me_names_the_caller_and_its_credential(self):
        # Arrange
        public_id = str(UserProfile.objects.get_or_create(user=self.alice)[0].public_id)
        # Act
        body = self.client.get(f"{API}/me", **_auth(self.raw)).json()["data"]
        # Assert
        assert (
            body["id"],
            body["username"],
            body["email"],
            body["credential"]["token_id"],
            body["credential"]["scopes"],
        ) == (
            public_id,
            "usr-alice",
            "alice@example.org",
            self.key.key_prefix,
            ["hub:users:read"],
        )

    def test_another_account_shows_its_public_card_only(self):
        # Arrange
        bob_id = str(UserProfile.objects.get_or_create(user=self.bob)[0].public_id)
        # Act
        body = self.client.get(f"{API}/{bob_id}", **_auth(self.raw)).json()["data"]
        # Assert
        assert sorted(body) == ["full_name", "id", "username"]

    def test_an_unknown_id_is_not_found(self):
        # Arrange
        url = f"{API}/00000000-0000-0000-0000-000000000000"
        # Act
        response = self.client.get(url, **_auth(self.raw))
        # Assert
        assert (response.status_code, response.json()["code"]) == (404, "api.not_found")

    def test_lookup_finds_accounts_by_username_without_emails(self):
        # Arrange
        query = {"q": "usr-b"}
        # Act
        body = self.client.get(API, query, **_auth(self.raw)).json()
        # Assert
        assert (
            [u["username"] for u in body["data"]],
            any("email" in u for u in body["data"]),
        ) == (["usr-bob"], False)

    def test_a_one_character_lookup_is_refused(self):
        # Arrange
        query = {"q": "u"}
        # Act
        response = self.client.get(API, query, **_auth(self.raw))
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "hub.query_too_short",
        )

    def test_a_token_without_the_scope_is_refused(self):
        # Arrange
        _row, raw = APIKey.create_key(self.alice, "w", scopes=["hub:projects:read"])
        # Act
        response = self.client.get(f"{API}/me", **_auth(raw))
        # Assert
        assert (response.status_code, response.json()["required_scope"]) == (
            403,
            "hub:users:read",
        )

    def test_a_legacy_project_scope_maps_to_v1(self):
        # Arrange
        _row, raw = APIKey.create_key(self.alice, "legacy", scopes=["project:read"])
        # Act
        body = self.client.get("/api/v1/hub/tokens", **_auth(raw))
        # Assert
        assert (
            body.status_code == 403
        )  # project:read grants hub:projects/files, not tokens


class LegacyUserSearchTest(TestCase):
    """The legacy collaborator lookup now requires a signed-in caller."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="usr-legacy", password=PASSWORD)

    def test_an_anonymous_search_is_refused(self):
        # Arrange
        url = "/api/users/search/"
        # Act
        response = Client().get(url, {"q": "usr"})
        # Assert
        assert response.status_code == 401

    def test_a_signed_in_search_still_answers_and_links_to_v1(self):
        # Arrange
        client = Client()
        client.force_login(self.user)
        # Act
        response = client.get("/api/users/search/", {"q": "usr-leg"})
        # Assert
        assert (
            [u["username"] for u in response.json()["users"]],
            "/api/v1/hub/users" in response.get("Link", ""),
        ) == (["usr-legacy"], True)
