#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Remote MCP connectors sign in with OAuth (Claude custom connectors, ChatGPT apps).

A connector cannot be handed a pasted ``scitex_…`` key. It points at the
credential-only hosted MCP (``/api/v1/mcp/auth``), meets the 401 challenge,
discovers the Hub's authorization server through the RFC 9728 / RFC 8414
documents at the server root, signs the person in at ``/oauth/`` and then
calls the tools with the access token, which grants the v1 scopes approved at
consent (``accounts_app.services.api_oauth``).

Real users, real django-oauth-toolkit tokens, the real URLconf; nothing mocked.
"""

from __future__ import annotations

import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import resolve
from django.utils import timezone
from oauth2_provider.models import AccessToken, Application

MCP = "/api/v1/mcp"
MCP_AUTH = "/api/v1/mcp/auth"
ACCEPT = "application/json, text/event-stream"


def _rpc(method, params=None):
    return json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    )


def _public_tools():
    from config.urls import _mcp_endpoint as endpoint

    return {n for n in endpoint.specs if endpoint.tier_of(n) == "public"}


def test_the_credential_only_mcp_route_is_mounted():
    # Arrange
    path = MCP_AUTH
    # Act
    match = resolve(path)
    # Assert
    assert match.url_name == "api-mcp-auth"


class DiscoveryDocumentsTest(TestCase):
    """What a connector reads before it signs anyone in."""

    def test_the_authorization_server_metadata_is_served_at_the_root(self):
        # Arrange: the issuer is /oauth, so RFC 8414 puts it here.
        path = "/.well-known/oauth-authorization-server/oauth"
        # Act
        doc = Client().get(path).json()
        # Assert
        assert (
            doc["issuer"].endswith("/oauth"),
            doc["authorization_endpoint"].endswith("/oauth/authorize/"),
            doc["token_endpoint"].endswith("/oauth/token/"),
            "S256" in doc["code_challenge_methods_supported"],
        ) == (True, True, True, True)

    def test_the_consent_page_offers_v1_scopes_but_never_full_access(self):
        # Arrange
        path = "/.well-known/oauth-authorization-server/oauth"
        # Act
        scopes = set(Client().get(path).json()["scopes_supported"])
        # Assert
        assert (
            "*:read" in scopes,
            "openid" in scopes,
            "*" in scopes,
            "mcp" in scopes,
        ) == (
            True,
            True,
            False,
            False,
        )

    def test_the_short_list_is_a_resource_of_its_own(self):
        # Arrange
        path = "/.well-known/oauth-protected-resource/api/v1/mcp/few/auth"
        # Act
        doc = Client().get(path).json()
        # Assert
        assert doc["resource"].endswith("/api/v1/mcp/few/auth")

    def test_the_protected_resource_document_names_the_route_and_its_server(self):
        # Arrange
        path = "/.well-known/oauth-protected-resource/api/v1/mcp/auth"
        # Act
        doc = Client().get(path).json()
        # Assert
        assert (
            doc["resource"].endswith(MCP_AUTH),
            [s.endswith("/oauth") for s in doc["authorization_servers"]],
            doc["bearer_methods_supported"],
        ) == (True, [True], ["header"])


class OAuthConnectorTest(TestCase):
    """An access token issued at /oauth/ drives the hosted MCP tools."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="connector-member")
        cls.app = Application.objects.create(
            name="A remote connector",
            user=cls.user,
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris="https://connector.example/callback",
        )

    def _token(self, scope, *, expires_in=3600, value=None, resource=None):
        value = value or f"oauth-test-{scope.replace(' ', '-').replace('*', 'all')}"
        AccessToken.objects.create(
            user=self.user,
            application=self.app,
            token=value,
            scope=scope,
            expires=timezone.now() + timedelta(seconds=expires_in),
            resource=resource or [],
        )
        return value

    def test_the_short_list_asks_for_a_sign_in(self):
        # Arrange
        body = _rpc("tools/list")
        # Act
        response = self._post(f"{MCP}/few/auth", body)
        # Assert
        assert (response.status_code, "WWW-Authenticate" in response) == (401, True)

    def test_a_signed_in_assistant_gets_the_short_list(self):
        # Arrange
        path = f"{MCP}/few/auth"
        token = self._token(
            "*:read", value="few", resource=[f"http://testserver{path}"]
        )
        # Act
        names = self._tools(token, path)
        # Assert
        assert (len(names) < 10, "find_tools" in names) == (True, True)

    def test_a_sign_in_for_the_short_list_is_not_good_for_the_whole(self):
        # Arrange
        token = self._token(
            "*:read", value="few", resource=[f"http://testserver{MCP}/few/auth"]
        )
        # Act
        response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 401

    def _post(self, path, body, token=None):
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        return Client().post(
            path, body, content_type="application/json", HTTP_ACCEPT=ACCEPT, **headers
        )

    def _tools(self, token, path=MCP_AUTH):
        response = self._post(path, _rpc("tools/list"), token)
        return {t["name"] for t in response.json()["result"]["tools"]}

    def test_no_credential_on_the_auth_route_is_the_401_that_starts_sign_in(self):
        # Arrange
        body = _rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
        # Act
        response = self._post(MCP_AUTH, body)
        # Assert
        assert (
            response.status_code,
            response["WWW-Authenticate"].startswith("Bearer"),
        ) == (
            401,
            True,
        )

    def test_the_anonymous_route_still_answers_without_a_credential(self):
        # Arrange: /api/v1/mcp keeps its anonymous public-tier session
        # (test_api_v1_mcp_mount pins which tools that session sees).
        body = _rpc("tools/list")
        # Act
        response = self._post(MCP, body)
        # Assert
        assert response.status_code == 200

    def test_an_access_token_lists_the_tools_its_consented_scopes_grant(self):
        # Arrange
        token = self._token("openid hub:projects:read")
        # Act
        names = self._tools(token)
        # Assert
        assert "hub_projects_list" in names

    def test_an_access_token_reaches_no_tool_beyond_its_scopes(self):
        # Arrange
        token = self._token("hub:projects:read")
        # Act
        names = self._tools(token)
        # Assert
        assert [
            n for n in names if not n.startswith("hub_") and n not in _public_tools()
        ] == []

    def test_openid_scopes_alone_grant_only_the_public_tools(self):
        # Arrange
        token = self._token("openid profile email")
        # Act
        names = self._tools(token)
        # Assert
        assert names == _public_tools()

    def test_a_stored_full_access_or_legacy_scope_grants_nothing(self):
        # Arrange: neither is offered at consent; a token naming one is inert.
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        token = self._token("* mcp", value="oauth-test-forbidden")
        # Act
        names = self._tools(token)
        # Assert
        assert names == _public_tools()

    def test_an_expired_access_token_is_a_401(self):
        # Arrange
        token = self._token(
            "hub:projects:read", expires_in=-60, value="oauth-test-expired"
        )
        # Act
        response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 401

    def test_a_revoked_access_token_is_a_401(self):
        # Arrange
        token = self._token("hub:projects:read", value="oauth-test-revoked")
        AccessToken.objects.get(
            application=self.app, scope="hub:projects:read"
        ).revoke()
        # Act
        response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 401

    def test_an_unknown_bearer_is_a_401(self):
        # Arrange
        token = "not-a-token-this-hub-issued"
        # Act
        response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 401

    def test_a_token_for_this_resource_is_accepted(self):
        # Arrange: RFC 8707 audience = the credential-only MCP route.
        token = self._token(
            "hub:projects:read",
            value="oauth-test-aud-ok",
            resource=[f"http://testserver{MCP_AUTH}"],
        )
        # Act
        response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 200

    def test_a_token_for_another_resource_is_a_401(self):
        # Arrange
        token = self._token(
            "hub:projects:read",
            value="oauth-test-aud-other",
            resource=["https://elsewhere.example/api"],
        )
        # Act
        response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 401

    def test_the_audience_is_the_public_https_url_behind_a_plain_http_proxy(self):
        # Arrange: dev's proxy forwards no scheme, so the request says http;
        # the token names the public https resource the connector was given.
        from django.test import override_settings
        from oauth2_provider.settings import oauth2_settings

        token = self._token(
            "hub:projects:read",
            value="oauth-test-aud-public",
            resource=[f"https://hub.example{MCP_AUTH}"],
        )
        provider = {
            **oauth2_settings.user_settings,
            "OIDC_ISS_ENDPOINT": "https://hub.example/oauth",
        }
        # Act
        with override_settings(OAUTH2_PROVIDER=provider):
            response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 200


class DelegationLimitsTest(TestCase):
    """Which OAuth tokens act on /api/v1, and what they never do."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="delegating-member")
        cls.other = User.objects.create_user(username="app-author")
        cls.own_app = Application.objects.create(
            name="Own tool",
            user=cls.user,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris="https://tool.example/cb",
        )
        cls.member_app = Application.objects.create(
            name="Someone's tool",
            user=cls.other,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris="https://tool.example/cb",
        )

    def _token(self, app, scope, value, resource=None):
        AccessToken.objects.create(
            user=self.user,
            application=app,
            token=value,
            scope=scope,
            expires=timezone.now() + timedelta(hours=1),
            resource=resource or [],
        )
        return value

    def _post(self, path, body, token):
        return Client().post(
            path,
            body,
            content_type="application/json",
            HTTP_ACCEPT=ACCEPT,
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

    def test_a_token_of_another_members_app_does_not_act_on_the_api(self):
        # Arrange
        token = self._token(self.member_app, "hub:projects:read", "deleg-member-app")
        # Act
        response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 401

    @override_settings(OAUTH_API_TRUSTED_CLIENT_IDS=frozenset())
    def test_a_staff_listed_app_acts_for_any_user(self):
        # Arrange
        token = self._token(self.member_app, "hub:projects:read", "deleg-listed")
        # Act
        with override_settings(
            OAUTH_API_TRUSTED_CLIENT_IDS=frozenset({self.member_app.client_id})
        ):
            response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 200

    def test_read_everything_does_not_reach_api_keys(self):
        # Arrange
        from apps.infra.accounts_app.services.api_oauth import delegated_grants

        # Act
        grants = delegated_grants("*:read", self.user)
        # Assert
        assert (
            "hub:tokens:read" in grants,
            "hub:spend-caps:read" in grants,
            "hub:projects:read" in grants,
        ) == (False, False, True)

    def test_an_oauth_caller_cannot_mint_an_api_key(self):
        # Arrange: a delegated caller that DOES hold the token-write scope, so
        # only the delegation refusal (not a missing scope) can stop it.
        from types import SimpleNamespace

        from scitex_sdk.app.api_exec import ApiCaller, ApiProblem

        from apps.infra.accounts_app.models.api_key import APIKey
        from apps.infra.hub_api import _tokens

        call = SimpleNamespace(
            caller=ApiCaller(
                user=self.user,
                scopes=("hub:tokens:write",),
                via="oauth",
                token_id="oauth:test",
                tier="member",
            ),
            params={"name": "minted"},
        )
        # Act
        try:
            _tokens.create_token(call)
            refused = None
        except ApiProblem as problem:
            refused = problem.status
        # Assert
        assert (refused, APIKey.objects.filter(user=self.user).count()) == (403, 0)

    def test_an_oauth_caller_cannot_rotate_an_api_key(self):
        # Arrange
        from types import SimpleNamespace

        from scitex_sdk.app.api_exec import ApiCaller, ApiProblem

        from apps.infra.hub_api import _tokens

        call = SimpleNamespace(
            caller=ApiCaller(
                user=self.user,
                scopes=("hub:tokens:write",),
                via="oauth",
                token_id="oauth:test",
                tier="member",
            ),
            params={},
            id="1",
        )
        # Act
        try:
            _tokens.rotate_token(call)
            refused = None
        except ApiProblem as problem:
            refused = problem.status
        # Assert
        assert refused == 403

    def test_a_connector_token_without_a_resource_is_refused(self):
        # Arrange
        from apps.infra.auth_app.oauth_connectors.models import ConnectorClient

        connector = Application.objects.create(
            name="Claude",
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris="https://claude.ai/cb",
        )
        ConnectorClient.objects.create(application=connector)
        token = self._token(connector, "hub:projects:read", "deleg-no-resource")
        # Act
        response = self._post(MCP_AUTH, _rpc("tools/list"), token)
        # Assert
        assert response.status_code == 401
