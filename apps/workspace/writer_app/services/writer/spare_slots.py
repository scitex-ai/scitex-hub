#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: apps/workspace/writer_app/services/writer/spare_slots.py

"""Spare compile containers need a scitex-writer that keeps them spare.

The compose files start four containers and let two work at once
(``SCITEX_WRITER_COMPILE_AT_ONCE``). scitex-writer before 2.60.0 does not know
that setting and would use all four together: twice the memory and processors
the server has set aside. With such a version this process names only as many
containers as may work, so one compose file is right with either.
"""

from __future__ import annotations

import logging
import os
from importlib import metadata

from packaging.version import Version

from .slot_compile import SLOTS

logger = logging.getLogger("scitex")

AT_ONCE = "SCITEX_WRITER_COMPILE_AT_ONCE"
#: The first scitex-writer that lets fewer containers work than there are.
KEEPS_SPARES = Version("2.60.0")


def name_only_what_may_work(environ=None, installed: str | None = None) -> None:
    """Shorten the list of containers for a scitex-writer that knows no spares.

    Called once when the process starts; what it starts inherits the list. An
    unusable number leaves no container: nothing is compiled, and the log says
    why, rather than too much at once.
    """
    environ = os.environ if environ is None else environ
    named = [f.strip() for f in environ.get(SLOTS, "").split(":") if f.strip()]
    at_once = environ.get(AT_ONCE, "").strip()
    if not named or not at_once:
        return
    installed = installed or metadata.version("scitex-writer")
    if Version(installed) >= KEEPS_SPARES:
        return
    usable = at_once.isdigit() and int(at_once) > 0
    kept = named[: int(at_once)] if usable else []
    if kept == named:
        return
    environ[SLOTS] = ":".join(kept)
    logger.error(
        "scitex-writer %s knows no spare compile containers (needs %s): "
        "%d of %d are used, %s=%s",
        installed,
        KEEPS_SPARES,
        len(kept),
        len(named),
        AT_ONCE,
        at_once,
    )


# EOF
