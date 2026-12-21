#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/scitex_hub/test_v1_client.py
"""The Hub client speaks the v1 contract (``/api/v1/hub/...``).

Every test drives the real client (``scitex_hub._v1``, ``scitex_hub.project``
or the installed CLI in a subprocess) against the real local HTTP server in
``conftest.py``: v1 paths, Bearer key, ``Idempotency-Key`` on writes, cursor
pagination and readable problem+json errors.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

from .conftest import KEY


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "scitex_hub", *args],
        capture_output=True,
        text=True,
        timeout=60,
        env=dict(os.environ),
    )


def test_list_reads_the_v1_projects_path(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_list

    # Act
    project_list()

    # Assert
    assert stub_hub_with_key.requests[0]["path"] == "/api/v1/hub/projects"


def test_list_follows_next_cursor_to_the_last_page(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_list

    # Act
    rows = project_list()

    # Assert
    assert [p["name"] for p in rows] == ["p0", "p1", "p2"]


def test_list_limit_stops_early(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_list

    # Act
    rows = project_list(limit=1)

    # Assert
    assert len(rows) == 1


def test_requests_carry_the_bearer_key(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_list

    # Act
    project_list()

    # Assert
    assert stub_hub_with_key.requests[0]["headers"]["Authorization"] == f"Bearer {KEY}"


def test_requests_name_the_client_in_the_user_agent(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_list

    # Act
    project_list()

    # Assert
    assert stub_hub_with_key.requests[0]["headers"]["User-Agent"].startswith(
        "scitex-hub/"
    )


def test_reads_carry_no_idempotency_key(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_list

    # Act
    project_list()

    # Assert
    assert "Idempotency-Key" not in stub_hub_with_key.requests[0]["headers"]


def test_create_posts_json_to_the_v1_collection(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_create

    # Act
    project_create("new-proj", description="d")

    # Assert
    sent = stub_hub_with_key.requests[-1]
    assert (sent["method"], sent["path"], sent["body"]) == (
        "POST",
        "/api/v1/hub/projects",
        {"name": "new-proj", "description": "d", "visibility": "private"},
    )


def test_create_carries_an_idempotency_key(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_create

    # Act
    project_create("new-proj")

    # Assert
    assert stub_hub_with_key.requests[-1]["headers"].get("Idempotency-Key")


def test_create_returns_the_created_project(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_create

    # Act
    created = project_create("new-proj")

    # Assert
    assert created["name"] == "new-proj"


def test_delete_confirms_with_the_handle_on_the_item_path(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_delete

    # Act
    project_delete("p1")

    # Assert
    sent = stub_hub_with_key.requests[-1]
    assert (sent["method"], sent["path"], sent["body"]) == (
        "DELETE",
        "/api/v1/hub/projects/alice~p1",
        {"confirm": "alice/p1"},
    )


def test_rename_posts_the_new_name_and_confirms_with_the_handle(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_rename

    # Act
    renamed = project_rename("p1", "p1-new")

    # Assert
    sent = stub_hub_with_key.requests[-1]
    assert (renamed, sent["method"], sent["path"], sent["body"]) == (
        {"handle": "alice/p1-new"},
        "POST",
        "/api/v1/hub/projects/alice~p1/rename",
        {"name": "p1-new", "confirm": "alice/p1"},
    )


def test_reset_names_the_project_and_confirms_with_its_handle(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_reset

    # Act
    plan = project_reset("p1", dry_run=True)
    project_reset("p1")

    # Assert
    dry, real = [
        r
        for r in stub_hub_with_key.requests
        if r["path"] == "/api/v1/hub/projects/reset"
    ]
    assert (
        plan,
        (dry["method"], dry["path"], dry["body"]),
        (real["method"], real["path"], real["body"]),
    ) == (
        {"dry_run": True},
        (
            "POST",
            "/api/v1/hub/projects/reset",
            {"project": "alice/p1", "dry_run": True},
        ),
        (
            "POST",
            "/api/v1/hub/projects/reset",
            {"project": "alice/p1", "confirm": "alice/p1"},
        ),
    )


def test_a_bare_slug_is_resolved_with_the_callers_username(stub_hub_with_key):
    # Arrange
    from scitex_hub.project import project_get

    # Act
    project_get("p2")

    # Assert
    assert stub_hub_with_key.requests[-1]["path"] == "/api/v1/hub/projects/alice~p2"


def _raised(fn, *args, **kwargs):
    """The exception ``fn`` raises, or ``None``."""
    try:
        fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - the test inspects it
        return exc
    return None


def test_no_key_raises_the_servers_401_problem(stub_hub):
    # Arrange
    from scitex_hub.project import project_list

    # Act
    exc = _raised(project_list)

    # Assert
    assert str(exc).startswith(
        "HTTP 401 api.unauthenticated: a valid token is required."
    )


def test_the_problem_link_is_made_absolute(stub_hub):
    # Arrange
    from scitex_hub.project import project_list

    # Act
    exc = _raised(project_list)

    # Assert
    assert exc.link == stub_hub.url + "/accounts/settings/api-keys/"


def test_an_operation_not_declared_is_refused(stub_hub):
    # Arrange
    from scitex_hub import _v1

    # Act
    exc = _raised(_v1.call, "hub.projects.archive", project_id="alice~p1")

    # Assert
    assert isinstance(exc, ValueError)


def test_an_operation_not_declared_sends_no_request(stub_hub):
    # Arrange
    from scitex_hub import _v1

    # Act
    _raised(_v1.call, "hub.projects.archive", project_id="alice~p1")

    # Assert
    assert stub_hub.requests == []


def test_an_input_the_operation_does_not_take_is_refused(stub_hub):
    # Arrange
    from scitex_hub import _v1

    # Act
    exc = _raised(_v1.call, "hub.projects.create", name="x", template="t")

    # Assert
    assert isinstance(exc, ValueError)


def test_cli_list_json_without_a_key_reports_401_not_404(stub_hub):
    # Arrange
    # Act
    result = _cli("project", "list", "--json")

    # Assert
    assert json.loads(result.stdout)["status"] == 401


def test_cli_list_without_a_key_exits_nonzero(stub_hub):
    # Arrange
    # Act
    result = _cli("project", "list", "--json")

    # Assert
    assert result.returncode == 1


def test_cli_list_json_with_a_key_returns_every_project(stub_hub_with_key):
    # Arrange
    # Act
    result = _cli("project", "list", "--json")

    # Assert
    assert len(json.loads(result.stdout)["projects"]) == 3


def test_cli_url_flag_overrides_the_environment(stub_hub_with_key):
    # Arrange
    url = stub_hub_with_key.url
    os.environ["SCITEX_HUB_URL"] = "http://127.0.0.1:9"  # nothing listens

    # Act
    result = _cli("project", "--url", url, "list", "--json")

    # Assert
    assert json.loads(result.stdout)["success"] is True


def test_mcp_project_list_tool_reports_the_problem(stub_hub):
    # Arrange
    import asyncio

    from scitex_hub._mcp_tools.project_crud import register_project_crud_tools

    tools = {}

    class _Registry:
        def tool(self):
            def _add(fn):
                tools[fn.__name__] = fn
                return fn

            return _add

    register_project_crud_tools(_Registry())

    # Act
    out = json.loads(asyncio.run(tools["project_list"]()))

    # Assert
    assert (out["success"], out["status"]) == (False, 401)


# EOF
