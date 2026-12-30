#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/_config/_url.py
"""The one place the client decides which SciTeX Hub server it talks to.

Every command (``auth``, ``account``, ``project``, ``workspace``, ``mcp``,
``sdk``, ``app``) and the Python API resolve the server through
:func:`hub_url`, so a fresh install and every subcommand agree.

Precedence (first match wins):

1. an explicit value (a ``--server`` / ``--url`` flag or ``server=`` argument);
2. the ``SCITEX_HUB_URL`` environment variable;
3. the config file key ``hub.url`` (legacy ``workspace.url`` still read),
   see :mod:`scitex_hub._config._loader`;
4. the server a cached login token was minted on (``token.json``);
5. :data:`DEFAULT_HUB_URL`.
"""

from __future__ import annotations

import os
from typing import Optional

#: The public SciTeX Hub.
DEFAULT_HUB_URL = "https://scitex.ai"

#: Environment variable that overrides the server for every command.
HUB_URL_ENV = "SCITEX_HUB_URL"


def _from_config() -> Optional[str]:
    """``hub.url`` (or legacy ``workspace.url``) from the config file, if any.

    PyYAML is optional; without it there is no config file to read, and this
    stays quiet rather than warning on every command.
    """
    try:
        import yaml  # noqa: F401
    except ImportError:
        return None
    from ._loader import get_config_value

    for section in ("hub", "workspace"):
        value = get_config_value(section, "url")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _from_token_cache() -> Optional[str]:
    """The ``server`` field of the cached login token, if any."""
    from ..account._auth import _read_cached_token

    server = (_read_cached_token() or {}).get("server")
    return str(server) if server else None


def hub_url(explicit: Optional[str] = None) -> str:
    """Resolve the SciTeX Hub base URL (no trailing slash)."""
    for candidate in (
        explicit,
        os.environ.get(HUB_URL_ENV),
        _from_config(),
        _from_token_cache(),
        DEFAULT_HUB_URL,
    ):
        if candidate and candidate.strip():
            return candidate.strip().rstrip("/")
    return DEFAULT_HUB_URL


__all__ = ["DEFAULT_HUB_URL", "HUB_URL_ENV", "hub_url"]

# EOF
