#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The Hub serves only the leaf operations it opted in (default deny).

``SCITEX_API_ENABLED_OPERATIONS`` (settings_api_tier) lists the leaf
operations the Hub exposes. A stand-in leaf, ``scitex-gate``, is installed for
real (discovered through ``importlib.metadata``, trusted by the Hub's own
``scitex-*`` pattern) with two operations; the Hub's v1 URLconf
(``config.urls_v1``) and catalogue are built from the settings, and a real API
key calls them through the Hub's caller, admission and meter:

- an operation not on the list is a 404 problem on REST, absent from hosted
  MCP ``tools/list``, refused on ``tools/call`` and absent from the catalogue;
- an operation on the list is served on all three;
- the deployed list names exact operation ids and covers every leaf operation
  the Hub serves.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import types
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from apps.infra.accounts_app.models.api_key import APIKey

PASSWORD = "TestPass123!"  # pragma: allowlist secret
ALLOWED = "gate.papers.list"
DENIED = "gate.drafts.list"


def _install_gate(root: Path) -> None:
    """Write the ``scitex-gate`` distribution metadata (its entry point)."""
    info = root / "scitex_gate-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: scitex-gate\nVersion: 1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[scitex.apis]\ngate = tests.config._allowlist_leaf:PLUGIN\n"
    )


def _hub_v1(enabled) -> dict:
    """Settings plus the Hub's v1 URLconf built under them, as config.urls does."""
    from scitex_sdk.app.api_serve import api_not_found_pattern

    from config.urls_v1 import v1_urlpatterns

    with override_settings(SCITEX_API_ENABLED_OPERATIONS=enabled):
        urls = types.ModuleType("hub_v1_allowlist_urls")
        urls.urlpatterns = v1_urlpatterns() + [api_not_found_pattern()]
    return {"SCITEX_API_ENABLED_OPERATIONS": enabled, "ROOT_URLCONF": urls}


def _sources_operation_ids() -> list:
    from scitex_sdk.app.api_ops import operations

    from apps.infra.public_app.services.api_catalog import _sources

    return sorted(
        op.operation_id for _dist, plugin in _sources() for op in operations(plugin)
    )


class OperationAllowlistTest(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = tempfile.mkdtemp(prefix="hub-allowlist-")
        _install_gate(Path(cls.site))
        sys.path.insert(0, cls.site)

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(cls.site)
        shutil.rmtree(cls.site, ignore_errors=True)
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        user = User.objects.create_user(username="gate-agent", password=PASSWORD)
        _k, cls.key = APIKey.create_key(user, "agent", scopes=["*"])

    def _serve(self, *extra):
        enabled = tuple(settings.SCITEX_API_ENABLED_OPERATIONS) + extra
        overrides = override_settings(**_hub_v1(enabled))
        overrides.enable()
        self.addCleanup(overrides.disable)

    def _get(self, path):
        return Client().get(path, HTTP_AUTHORIZATION=f"Bearer {self.key}")

    def _rpc(self, method, params=None):
        message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return Client().post(
            "/api/v1/mcp",
            json.dumps(message),
            content_type="application/json",
            HTTP_ACCEPT="application/json, text/event-stream",
            HTTP_AUTHORIZATION=f"Bearer {self.key}",
        )

    # --- an operation opted in -------------------------------------------

    def test_an_allowlisted_operation_is_served_over_rest(self):
        # Arrange
        self._serve(ALLOWED)
        # Act
        response = self._get("/api/v1/gate/papers")
        # Assert
        assert (response.status_code, response.json()["data"]) == (200, [{"id": "p1"}])

    def test_an_allowlisted_operation_is_an_mcp_tool_and_in_the_catalogue(self):
        # Arrange
        self._serve(ALLOWED)
        # Act
        tools = {t["name"] for t in self._rpc("tools/list").json()["result"]["tools"]}
        # Assert
        assert ("gate_papers_list" in tools, ALLOWED in _sources_operation_ids()) == (
            True,
            True,
        )

    # --- an operation left out ------------------------------------------

    def test_an_operation_left_out_is_a_404_problem_like_a_missing_route(self):
        # Arrange
        self._serve(ALLOWED)
        # Act
        answers = [self._get(p) for p in ("/api/v1/gate/drafts", "/api/v1/gate/none")]
        # Assert
        assert [
            (r.status_code, r["Content-Type"], r.json()["code"]) for r in answers
        ] == [(404, "application/problem+json", "api.not_found")] * 2

    def test_an_operation_left_out_is_not_an_mcp_tool(self):
        # Arrange
        self._serve(ALLOWED)
        # Act
        tools = {t["name"] for t in self._rpc("tools/list").json()["result"]["tools"]}
        # Assert
        assert "gate_drafts_list" not in tools

    def test_calling_an_operation_left_out_over_mcp_is_refused(self):
        # Arrange
        self._serve(ALLOWED)
        # Act
        answer = self._rpc(
            "tools/call", {"name": "gate_drafts_list", "arguments": {}}
        ).json()
        # Assert
        assert answer["error"]["message"] == "Unknown tool: gate_drafts_list"

    def test_an_operation_left_out_is_absent_from_the_catalogue(self):
        # Arrange
        self._serve(ALLOWED)
        # Act
        ids = _sources_operation_ids()
        # Assert
        assert DENIED not in ids

    def test_a_trusted_leaf_nobody_listed_is_not_served_at_all(self):
        # Arrange
        self._serve()
        # Act
        response = self._get("/api/v1/gate/papers")
        # Assert
        assert (response.status_code, ALLOWED in _sources_operation_ids()) == (
            404,
            False,
        )


# --- the deployed list --------------------------------------------------------


def test_the_deployed_list_names_exact_operation_ids():
    # Arrange
    enabled = settings.SCITEX_API_ENABLED_OPERATIONS
    # Act
    patterns = [name for name in enabled if any(c in name for c in "*?[")]
    # Assert
    assert (bool(enabled), patterns) == (True, [])


def test_every_public_tier_entry_names_an_enabled_operation():
    # Arrange
    tiered = set(settings.SCITEX_API_PUBLIC_TIER) | set(
        getattr(settings, "SCITEX_API_MCP_TOOL_TIERS", None) or {}
    )
    # Act
    dead = sorted(
        name
        for name in tiered
        if not name.startswith("hub.")
        and name not in settings.SCITEX_API_ENABLED_OPERATIONS
    )
    # Assert
    assert dead == []
