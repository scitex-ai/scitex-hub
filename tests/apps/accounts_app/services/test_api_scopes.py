"""v1 scope grammar, the legacy mapping (API-A005) and mint coverage."""

from __future__ import annotations

from types import SimpleNamespace

from apps.infra.accounts_app.services.api_scopes import (
    covers,
    effective_scopes,
    is_v1_scope,
)

MEMBER = SimpleNamespace(is_staff=False)
OPERATOR = SimpleNamespace(is_staff=True)


def test_v1_scopes_and_wildcards_are_recognised():
    # Arrange
    scopes = [
        "*",
        "*:read",
        "hub:*",
        "hub:*:write",
        "hub:tokens:read",
        "live-paper:papers:*",
    ]
    # Act
    found = [is_v1_scope(s) for s in scopes]
    # Assert
    assert all(found)


def test_legacy_and_malformed_names_are_not_v1():
    # Arrange
    scopes = [
        "publish",
        "mcp",
        "project:read",
        "Hub:tokens:read",
        "hub::read",
        "*:admin",
    ]
    # Act
    found = [is_v1_scope(s) for s in scopes]
    # Assert
    assert not any(found)


def test_legacy_names_map_per_a005():
    # Arrange
    stored = ["publish", "project:read", "scholar:read", "unknown"]
    # Act
    granted = effective_scopes(stored, MEMBER)
    # Assert
    assert granted == (
        "live-paper:papers:write",
        "hub:projects:read",
        "hub:files:read",
        "scholar:*:read",
    )


def test_api_and_mcp_grant_everything_to_operators_only():
    # Arrange
    stored = ["api", "mcp"]
    # Act
    pair = (effective_scopes(stored, MEMBER), effective_scopes(stored, OPERATOR))
    # Assert
    assert pair == ((), ("*",))


def test_coverage_follows_the_wildcards_and_write_implies_read():
    # Arrange
    cases = [
        (["*"], "hub:tokens:write", True),
        (["*:read"], "hub:tokens:read", True),
        (["*:read"], "hub:tokens:write", False),
        (["*:read"], "*", False),
        (["*:write"], "*", True),
        (["hub:*:write"], "hub:projects:read", True),
        (["hub:tokens:write"], "hub:tokens:read", True),
        (["hub:tokens:write"], "hub:*", False),
        (["hub:tokens:read"], "dataset:datasets:read", False),
    ]
    # Act
    found = [covers(granted, requested) for granted, requested, _ in cases]
    # Assert
    assert found == [expected for _, _, expected in cases]
