#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-28 21:31:00 (ywatanabe)"
# File: /home/ywatanabe/proj/scitex-hub/apps/public_app/views/utils.py
# ----------------------------------------
from __future__ import annotations

import os

__FILE__ = "./apps/public_app/views/utils.py"
__DIR__ = os.path.dirname(__FILE__)
# ----------------------------------------

"""
Utility Views

Helper views and shared functionality.
"""

import logging


logger = logging.getLogger("scitex")


def demo(request):
    """``/demo/``: the guided read-only demo of the public showcase project.

    Four public pages link here ("Watch Demo", "Try Demo", "Live Demo",
    "Interactive Demo") and the landing page's primary button does too. When
    no public showcase with a Live Paper is available, the visitor goes to the
    demo video catalogue (``/demos/``), never to a dead end. See
    ``guided_demo`` for what the page shows and why nothing on it executes.
    """
    from .guided_demo import guided_demo

    return guided_demo(request)


# EOF
