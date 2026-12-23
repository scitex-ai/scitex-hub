#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: config/settings/_offered_apps.py
"""Which installed apps this Hub offers to its users: the one place to decide.

A package declares an app with a ``scitex.apps`` entry point, but a package is
often installed only as a library (scitex-audio transcribes for the chat and
declares an "audio" app since 0.4.1). Installing it must not put an app in
front of users, so an app is added to Django, mounted, listed and documented
only when its entry-point name is offered here.

TO OFFER AN APP, either

* add its entry-point name to :data:`OFFERED_APPS` (every deployment), or
* name it in ``SCITEX_HUB_OFFERED_APPS`` (comma-separated, one deployment).

If the app also declares API operations, admit those too: they are a separate
decision, ``SCITEX_API_ENABLED_OPERATIONS`` in settings_api_tier.py.

An installed app that is not offered is named in the log once at start.
"""

from __future__ import annotations

import logging
import os
from typing import Iterable

logger = logging.getLogger(__name__)

OFFERED_APPS_VARIABLE = "SCITEX_HUB_OFFERED_APPS"

#: ``scitex.apps`` entry-point names, not distribution names. A name that is
#: not installed does nothing.
OFFERED_APPS: tuple[str, ...] = (
    "agents",
    "cards",
    "clew",
    "dataset",
    "figrecipe",
    "live-paper",
    "scholar",
    "seri",  # customer app, installed on some deployments only
    "stats",
    "storage",
    "writer",
)


def offered_names() -> frozenset[str]:
    """:data:`OFFERED_APPS` plus the names this deployment adds."""
    added = os.environ.get(OFFERED_APPS_VARIABLE, "").split(",")
    return frozenset(OFFERED_APPS) | {name.strip() for name in added if name.strip()}


def offered_plugin_apps(discovered: Iterable) -> list:
    """The discovered apps this Hub offers, in their order."""
    names = offered_names()
    return [plugin for plugin in discovered if plugin.name in names]


def log_held_back_apps(discovered: Iterable) -> None:
    """Name the installed apps that are not offered, and how to offer them."""
    names = offered_names()
    held_back = [plugin for plugin in discovered if plugin.name not in names]
    if held_back:
        logger.warning(
            "Installed but not offered as an app: %s. The package still works as "
            "a Python library. To offer the app, add its name to OFFERED_APPS in "
            "config/settings/_offered_apps.py or to %s.",
            ", ".join(
                f"{plugin.name} ({plugin.distribution or 'unknown package'})"
                for plugin in held_back
            ),
            OFFERED_APPS_VARIABLE,
        )


# EOF
