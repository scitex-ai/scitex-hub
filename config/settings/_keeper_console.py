#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: config/settings/_keeper_console.py
"""Settings for scitex-security's keeper console, mounted at /security/keeper/.

The operator approves or refuses fleet secret grants on that page; the keeper
itself runs on a separate host and is reached through the
``secret relay-review`` forced command (scitex-security
docs/keeper-web-approval.md). Two settings-time decisions live here: whether
the app is installed, and the argv that reaches the keeper. Neither may stop
the site from loading: unconfigured, the page says the keeper is not
connected (config/keeper_review.py).
"""

from __future__ import annotations

import json
import logging
import shlex
from importlib.util import find_spec

logger = logging.getLogger(__name__)

#: The package's app module. It ships no apps.py, so the bare entry's label is
#: "_django"; no other hub entry claims that label (figrecipe, writer and cards
#: resolve to explicit labels).
KEEPER_APP = "scitex_security._django"


def keeper_console_apps() -> list[str]:
    """``INSTALLED_APPS`` entries for the keeper console, if the package has it.

    Installed so its templates resolve; the URLs are mounted by
    config/urls_mounts.py:_keeper_patterns. Gated on the submodule, not the
    distribution: a scitex-security without ``_django`` skips cleanly.
    """
    try:
        present = find_spec(KEEPER_APP) is not None
    except ImportError:  # scitex_security itself absent
        present = False
    return [KEEPER_APP] if present else []


def keeper_review_relay(
    raw: str | None, *, name: str = "SCITEX_SECURITY_KEEPER_REVIEW_RELAY"
) -> list[str] | None:
    """The argv scitex-security's review page runs to reach the keeper.

    ``SCITEX_SECURITY_KEEPER_REVIEW_RELAY`` is the PACKAGE's setting name
    (scitex_security._django.review reads it from django.conf.settings), so
    the environment variable has the same name rather than a hub alias.
    Accepted: a JSON array (``["ssh", "-T", "scitex-keeper-review"]``) or
    shell words (``ssh -T scitex-keeper-review``). Unset or empty -> None.
    Malformed -> None and an ERROR in the log: a bad value must leave the
    review page disconnected, never stop settings from loading. ``name`` is
    the variable the value came from, for that log line.
    """
    text = (raw or "").strip()
    if not text:
        return None
    try:
        argv = json.loads(text) if text.startswith("[") else shlex.split(text)
    except ValueError:
        argv = None
    if not isinstance(argv, list) or not argv or not all(
        isinstance(a, str) and a for a in argv
    ):
        logger.error(
            "%s is not an argv (JSON array or shell words); "
            "the keeper stays disconnected",
            name,
        )
        return None
    return argv


# EOF
