#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/scitex_hub/test_hub_url.py
"""One default server (https://scitex.ai), resolved in one place, for every command.

``clean_hub_env`` (conftest) clears the server/credential env vars and points
HOME and the working directory at an empty tmp dir, so these exercise the
real resolver with nothing configured.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "scitex_hub"
STALE_DEFAULTS = re.compile(
    r"https?://(localhost|127\.0\.0\.1):8000|https?://scitex\.cloud|scitex-hub\.com"
)


def test_default_is_scitex_ai(clean_hub_env):
    # Arrange
    from scitex_hub._config._url import hub_url

    # Act
    url = hub_url()

    # Assert
    assert url == "https://scitex.ai"


def test_env_var_overrides_the_default(clean_hub_env):
    # Arrange
    from scitex_hub._config._url import hub_url

    os.environ["SCITEX_HUB_URL"] = "https://dev.example/"

    # Act
    url = hub_url()

    # Assert
    assert url == "https://dev.example"


def test_explicit_value_overrides_the_env_var(clean_hub_env):
    # Arrange
    from scitex_hub._config._url import hub_url

    os.environ["SCITEX_HUB_URL"] = "https://dev.example"

    # Act
    url = hub_url("https://flag.example")

    # Assert
    assert url == "https://flag.example"


def test_config_key_hub_url_is_read(clean_hub_env, tmp_path):
    # Arrange
    from scitex_hub._config._url import hub_url

    (tmp_path / ".scitex").mkdir()
    (tmp_path / ".scitex" / "scitex-hub.yaml").write_text(
        "hub:\n  url: https://config.example\n"
    )

    # Act
    url = hub_url()

    # Assert
    assert url == "https://config.example"


def test_python_api_client_uses_the_default(clean_hub_env):
    # Arrange
    from scitex_hub._api import CloudClient

    # Act
    client = CloudClient()

    # Assert
    assert client.base_url == "https://scitex.ai"


def test_mcp_tools_use_the_default(clean_hub_env):
    # Arrange
    from scitex_hub._mcp_tools.api import _get_config

    # Act
    config = _get_config()

    # Assert
    assert config["base_url"] == "https://scitex.ai"


def test_account_commands_use_the_default(clean_hub_env):
    # Arrange
    from scitex_hub._cli._account._token import _resolve_server

    # Act
    url = _resolve_server(None)

    # Assert
    assert url == "https://scitex.ai"


def test_workspace_commands_use_the_default(clean_hub_env):
    # Arrange
    from scitex_hub._cli._workspace_auth import get_server_url

    # Act
    url = get_server_url(None)

    # Assert
    assert url == "https://scitex.ai"


def test_sdk_commands_point_the_platform_client_at_the_default(clean_hub_env):
    # Arrange
    from scitex_sdk.app.sdk._client import get_client

    from scitex_hub._cli.sdk import _configure_platform_client

    # Act
    _configure_platform_client(None)

    # Assert
    assert get_client().base_url == "https://scitex.ai"


def test_no_stale_default_server_is_shipped():
    # Arrange
    files = [
        p
        for p in SRC.rglob("*")
        if p.suffix == ".py"
        and "_sphinx_html" not in p.parts
    ]

    # Act
    stale = [str(p) for p in files if STALE_DEFAULTS.search(p.read_text("utf-8"))]

    # Assert
    assert stale == []


# EOF
