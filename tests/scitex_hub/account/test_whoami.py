#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/scitex_hub/account/test_whoami.py
"""Unit tests for ``scitex_hub.account.whoami``.

``whoami`` reads the v1 ``hub.users.get`` (``user_id="me"``) answer. The
transport is the hand-rolled fake call function below (no ``monkeypatch``);
the real HTTP path is covered in ``tests/scitex_hub/test_v1_client.py``. One
assertion per test, AAA-marker comments mandatory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ME = {
    "id": "6f1c0000-0000-0000-0000-000000000000",
    "username": "ywatanabe",
    "full_name": "Y W",
    "email": "ywatanabe@scitex.ai",
    "plan": "free",
    "is_staff": False,
    "created_at": "2026-01-01T00:00:00Z",
    "credential": {"via": "token", "scopes": ["*"], "token_id": "sk_ab12"},
}


@dataclass
class _FakeCall:
    """Hand-rolled stand-in for ``scitex_hub._v1.call_data``."""

    response: dict[str, Any] = field(default_factory=lambda: dict(ME))
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def __call__(self, operation_id: str, **params: Any) -> dict[str, Any]:
        self.calls.append((operation_id, params))
        return self.response


def test_whoami_calls_the_v1_users_me_operation():
    # Arrange
    from scitex_hub.account.whoami import whoami

    fake = _FakeCall()

    # Act
    whoami(call_fn=fake)

    # Assert
    assert fake.calls[-1][:1] == ("hub.users.get",)


def test_whoami_asks_for_me():
    # Arrange
    from scitex_hub.account.whoami import whoami

    fake = _FakeCall()

    # Act
    whoami(call_fn=fake)

    # Assert
    assert fake.calls[-1][1]["user_id"] == "me"


def test_whoami_returns_email():
    # Arrange
    from scitex_hub.account.whoami import whoami

    # Act
    out = whoami(call_fn=_FakeCall())

    # Assert
    assert out["email"] == "ywatanabe@scitex.ai"


def test_whoami_passes_the_server_override():
    # Arrange
    from scitex_hub.account.whoami import whoami

    fake = _FakeCall()

    # Act
    whoami(server="https://override.example", call_fn=fake)

    # Assert
    assert fake.calls[-1][1]["server"] == "https://override.example"


def test_cli_whoami_json_carries_the_email_from_the_v1_shape(v1_server_me):
    # Arrange
    import os
    import subprocess
    import sys

    argv = [sys.executable, "-m", "scitex_hub", "account", "whoami", "--json"]

    # Act
    result = subprocess.run(
        argv, capture_output=True, text=True, timeout=60, env=dict(os.environ)
    )

    # Assert
    assert "alice@example.org" in result.stdout + result.stderr


# EOF
