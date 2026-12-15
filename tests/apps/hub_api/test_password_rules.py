"""GET /api/v1/hub/password-rules over real HTTP: parameters only, never a value."""

from __future__ import annotations

import pytest
from django.test import Client

from apps.workspace.tools_app.password import rules

API = "/api/v1/hub/password-rules"

pytestmark = pytest.mark.django_db


def _row():
    return Client().get(API).json()["data"][0]


def test_an_anonymous_caller_reads_the_rules():
    # Arrange
    client = Client()
    # Act
    response = client.get(API)
    # Assert
    assert (response.status_code, len(response.json()["data"])) == (200, 1)


def test_the_row_has_exactly_the_documented_fields():
    # Arrange
    expected = {
        "id",
        "notice",
        "page_url",
        "generate_url",
        "snippets",
        *rules(),
    }
    # Act
    fields = set(_row())
    # Assert
    assert fields == expected


def test_the_row_carries_the_rule_set_the_page_uses():
    # Arrange
    rule_set = rules()
    # Act
    row = _row()
    # Assert
    assert {k: row[k] for k in rule_set} == rule_set


def test_the_answer_is_the_same_on_every_call():
    # Arrange: an answer that held a generated value would differ per call.
    first = Client().get(API).content
    # Act
    second = Client().get(API).content
    # Assert
    assert first == second


def test_the_row_names_the_page_and_the_generate_operation():
    # Arrange
    expected = ("/apps/tools/generate-password/", "/api/v1/hub/passwords/generate")
    # Act
    row = _row()
    # Assert
    assert (row["page_url"], row["generate_url"]) == expected


def test_the_python_snippet_is_valid_python_using_secrets():
    # Arrange
    source = _row()["snippets"]["python"]
    # Act
    compile(source, "reference.py", "exec")
    # Assert
    assert "secrets.choice" in source


def test_the_javascript_snippet_uses_the_crypto_random_source():
    # Arrange
    source = _row()["snippets"]["javascript"]
    # Act
    sources = ("crypto.getRandomValues" in source, "Math.random" in source)
    # Assert
    assert sources == (True, False)


def test_the_rules_are_a_public_mcp_tool():
    # Arrange
    from config.urls import _mcp_endpoint as endpoint

    # Act
    tier = endpoint.tier_of("hub_password_rules_list")
    # Assert
    assert tier == "public"
