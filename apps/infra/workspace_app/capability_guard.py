#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Keep text that names our own machines out of the public capabilities answer.

A SAFETY NET, NOT THE CURE. Rows are built from text written elsewhere (app
manifests, the skills packages ship). That text should not name a development
machine, a home directory or a private address in the first place; the cure is
to fix it where it is written. Until then a row whose text matches one of the
patterns below is not served at that level. The text is never rewritten: the
row is given at the next lower level that is clean, or left out and counted.

All patterns live here and nowhere else.
"""

from __future__ import annotations

import re
from functools import lru_cache

from django.conf import settings

#: A home directory: ``/home/<name>``.
HOME_PATH = r"(?<![\w.-])/home/\w"
#: A private IPv4 address: 10.x, 172.16-31.x, 192.168.x, 100.64-127.x.
PRIVATE_IPV4 = (
    r"(?<![\d.])(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168"
    r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?!\d)"
)
#: Host-name shapes of our own machines, when the setting names none.
#: ``SCITEX_HUB_CAPABILITIES_DENIED_HOSTS`` replaces the list.
DEFAULT_DENIED_HOSTS = (
    r"compute-\d+",
    r"nas-?\d+",
    r"scitex-laptop-\d+",
    r"ywata-",
    r"spartan",
)


def denied_hosts() -> tuple:
    """The host-name patterns in force (the default when the setting is empty)."""
    named = getattr(settings, "SCITEX_HUB_CAPABILITIES_DENIED_HOSTS", None)
    return tuple(named) if named else DEFAULT_DENIED_HOSTS


@lru_cache(maxsize=8)
def _pattern(hosts: tuple) -> re.Pattern:
    host = r"(?<![A-Za-z0-9])(?:" + "|".join(hosts) + ")"
    return re.compile(f"{HOME_PATH}|{PRIVATE_IPV4}|{host}", re.IGNORECASE)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def is_internal(row) -> bool:
    """Whether any text of ``row`` matches an internal-detail pattern."""
    pattern = _pattern(denied_hosts())
    return any(pattern.search(text) for text in _strings(row))


def highest_clean(build, level: int) -> dict | None:
    """``build(lv)`` at the highest ``lv`` up to ``level`` that is clean, else none."""
    for wanted in range(level, -1, -1):
        row = build(wanted)
        if not is_internal(row):
            return row
    return None


# EOF
