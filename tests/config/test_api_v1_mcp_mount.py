#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hosted MCP for ordinary user keys at /api/v1/mcp (API contract v1 section 11).

scitex-sdk serves the admitted operations as MCP tools; the hub mounts it with
one urlpatterns line and authenticates through its SCITEX_API_CALLER, so a
personal API key of a NON-operator user lists and calls the tools its scopes
grant. The operator-only /mcp (config/asgi.py) is untouched.

Real users, real API keys, the real URLconf; nothing is mocked.
"""

from __future__ import annotations

import json

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import resolve

from apps.infra.accounts_app.models.api_key import APIKey

MCP = "/api/v1/mcp"
ACCEPT = "application/json, text/event-stream"


def _rpc(method, params=None, rpc_id=1):
    return json.dumps(
        {"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": params or {}}
    )


def _public_tools():
    """Tools of public operations: every caller sees them (API-A004)."""
    from config.urls import _mcp_endpoint as endpoint

    return {n for n in endpoint.specs if endpoint.tier_of(n) == "public"}


def test_the_mcp_endpoint_is_mounted_from_the_sdk():
    # Arrange
    path = MCP
    # Act
    match = resolve(path)
    # Assert
    assert match.url_name == "api-mcp"


class HostedMcpUserKeyTest(TestCase):
    """A plain member's key, scoped to dataset reads, over the MCP endpoint."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="mcp-member")
        _, cls.dataset_key = APIKey.create_key(
            user=cls.user, name="agent", scopes=["dataset:*:read"]
        )
        _, cls.hub_key = APIKey.create_key(
            user=cls.user, name="platform", scopes=["hub:*:read"]
        )
        _, cls.legacy_key = APIKey.create_key(
            user=cls.user, name="legacy", scopes=["publish"]
        )

    def _post(self, body, key=None, **headers):
        if key:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {key}"
        return Client().post(
            MCP, body, content_type="application/json", HTTP_ACCEPT=ACCEPT, **headers
        )

    def _tools(self, key):
        response = self._post(_rpc("tools/list"), key)
        return [t["name"] for t in response.json()["result"]["tools"]]

    def test_a_member_key_is_not_refused_as_non_operator(self):
        # Arrange
        body = _rpc("tools/list")
        # Act
        response = self._post(body, self.dataset_key)
        # Assert
        assert response.status_code == 200

    def test_a_member_key_lists_the_tools_its_scopes_grant(self):
        # Arrange
        key = self.dataset_key
        # Act
        names = self._tools(key)
        # Assert
        assert "dataset_datasets_list" in names

    def test_every_listed_tool_is_inside_the_key_scope(self):
        # Arrange
        key = self.dataset_key
        # Act
        names = self._tools(key)
        # Assert
        assert [
            n for n in names if not n.startswith("dataset_") and n not in _public_tools()
        ] == []

    def test_the_hub_dock_is_served_as_tools_too(self):
        # Arrange
        key = self.hub_key
        # Act
        names = self._tools(key)
        # Assert
        assert "hub_users_list" in names

    def test_a_key_without_derived_scopes_lists_only_public_tools(self):
        # Arrange
        key = self.legacy_key
        # Act
        names = self._tools(key)
        # Assert
        assert set(names) == _public_tools()

    def test_initialize_negotiates_the_current_protocol(self):
        # Arrange
        params = {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {}}
        # Act
        response = self._post(_rpc("initialize", params), self.dataset_key)
        # Assert
        assert response.json()["result"]["protocolVersion"] == "2025-11-25"

    def test_a_write_tool_outside_the_scope_is_a_structured_error(self):
        # Arrange
        body = _rpc(
            "tools/call",
            {"name": "dataset_project_datasets_create", "arguments": {}},
        )
        # Act
        result = self._post(body, self.dataset_key).json()["result"]
        # Assert
        assert (result["isError"], result["structuredContent"]["code"]) == (
            True,
            "api.insufficient_scope",
        )

    def test_no_key_is_a_401_bearer_challenge(self):
        # Arrange
        body = _rpc("tools/list")
        # Act
        response = self._post(body)
        # Assert
        assert (response.status_code, response["WWW-Authenticate"][:6]) == (
            401,
            "Bearer",
        )

    def test_an_invalid_key_is_a_401(self):
        # Arrange
        body = _rpc("tools/list")
        # Act
        response = self._post(body, "scitex_not_a_real_key")
        # Assert
        assert response.status_code == 401

    def test_a_browser_session_cannot_drive_tools(self):
        # Arrange
        client = Client()
        client.force_login(self.user)
        # Act
        response = client.post(
            MCP, _rpc("tools/list"), content_type="application/json", HTTP_ACCEPT=ACCEPT
        )
        # Assert
        assert response.status_code == 401
