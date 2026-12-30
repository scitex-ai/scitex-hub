#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/scitex_hub/test_project_create_category.py

"""Unit tests for ``scitex_hub.project.project_create`` category/app surface.

Covers the operator-12845 publish-flow client tidy:
- ``category`` validates against ``PROJECT_CATEGORIES``.
- ``category="app"`` auto-suffixes the name with ``_app`` (unless already
  present) and sends ``is_app=True`` in the payload.
- ``app_category`` is only valid when ``category="app"``.
- ``app_category`` round-trips through the payload when present.

No mocks, no monkeypatch. ``project_create`` exposes a ``request_fn``
dependency-injection seam: tests pass a small hand-rolled
``_FakeRequester`` that records calls on a real attribute.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest


@dataclass
class _FakeRequester:
    """Hand-rolled stand-in for the v1 call function (``_v1.call_data``).

    Returns a fixed response dict, records each invocation's
    (operation_id, params) on ``self.calls``.
    """

    response: dict[str, Any] = field(
        default_factory=lambda: {
            "id": "ywatanabe~my-tool_app",
            "handle": "ywatanabe/my-tool_app",
            "name": "my-tool_app",
            "is_app": True,
            "web_url": "/ywatanabe/my-tool_app/",
        }
    )
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def __call__(self, operation_id: str, **params: Any) -> dict[str, Any]:
        self.calls.append((operation_id, params))
        return self.response

    @property
    def last_payload(self) -> dict[str, Any]:
        """Last params the production code sent us."""
        return self.calls[-1][1]

    @property
    def last_operation(self) -> str:
        return self.calls[-1][0]

    @property
    def called(self) -> bool:
        return bool(self.calls)


@dataclass
class _RefusingRequester:
    """Stand-in that answers like the server refusing a duplicate name."""

    def __call__(self, operation_id: str, **params: Any) -> dict[str, Any]:
        from scitex_hub._v1 import HubApiError

        raise HubApiError(
            409,
            {"code": "hub.project_exists", "detail": "name conflict"},
            server="https://hub.test.example",
        )


def test_project_categories_constant_is_closed_set():
    # Arrange
    from scitex_hub.project import PROJECT_CATEGORIES

    # Act
    actual = tuple(PROJECT_CATEGORIES)

    # Assert
    assert actual == ("project", "app")


def test_invalid_category_raises_value_error():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()
    raised: Exception | None = None

    # Act
    try:
        project_create("my-thing", category="not-a-category", call_fn=fake)
    except ValueError as exc:
        raised = exc

    # Assert
    assert raised is not None and "category must be one of" in str(raised)


def test_invalid_category_does_not_call_server():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    try:
        project_create("my-thing", category="not-a-category", call_fn=fake)
    except ValueError:
        pass

    # Assert
    assert fake.called is False


def test_default_category_sends_no_is_app():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    project_create("my-research", call_fn=fake)

    # Assert
    assert "is_app" not in fake.last_payload


def test_default_category_does_not_apply_app_suffix():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    project_create("my-research", call_fn=fake)

    # Assert
    assert fake.last_payload["name"] == "my-research"


def test_app_category_sets_is_app_true():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    project_create("my-tool", category="app", call_fn=fake)

    # Assert
    assert fake.last_payload["is_app"] is True


def test_app_category_appends_app_suffix():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    project_create("my-tool", category="app", call_fn=fake)

    # Assert
    assert fake.last_payload["name"] == "my-tool_app"


def test_app_category_skips_suffix_when_already_present():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    project_create("already_app", category="app", call_fn=fake)

    # Assert
    assert fake.last_payload["name"] == "already_app"


def test_app_category_with_app_subcategory_round_trips():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    project_create("my-tool", category="app", app_category="writing", call_fn=fake)

    # Assert
    assert fake.last_payload["app_category"] == "writing"


def test_project_category_with_app_subcategory_raises():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()
    raised: Exception | None = None

    # Act
    try:
        project_create(
            "my-thing",
            category="project",
            app_category="writing",
            call_fn=fake,
        )
    except ValueError as exc:
        raised = exc

    # Assert
    assert raised is not None and "app_category is only valid" in str(raised)


def test_project_category_with_app_subcategory_does_not_call_server():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    try:
        project_create(
            "my-thing",
            category="project",
            app_category="writing",
            call_fn=fake,
        )
    except ValueError:
        pass

    # Assert
    assert fake.called is False


def test_app_subcategory_omitted_keeps_payload_without_key():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    project_create("my-tool", category="app", call_fn=fake)

    # Assert
    assert "app_category" not in fake.last_payload


def test_create_calls_the_v1_create_operation():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    project_create("my-research", call_fn=fake)

    # Assert
    assert fake.last_operation == "hub.projects.create"


def test_create_refuses_a_template_instead_of_ignoring_it():
    # Arrange
    from scitex_hub.project import project_create

    fake = _FakeRequester()

    # Act
    # Assert
    with pytest.raises(ValueError, match="templates are not available"):
        project_create("my-research", template="scitex_minimal", call_fn=fake)


def test_server_error_propagates_as_runtime_error():
    # Arrange
    from scitex_hub.project import project_create

    failing = _RefusingRequester()
    raised: Exception | None = None

    # Act
    try:
        project_create("my-tool", category="app", call_fn=failing)
    except RuntimeError as exc:
        raised = exc

    # Assert
    assert raised is not None and "name conflict" in str(raised)


# EOF
