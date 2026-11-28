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

from django.shortcuts import redirect

logger = logging.getLogger("scitex")


def demo(request):
    """Send ``/demo/`` to the demo catalogue.

    Four public pages link here ("Watch Demo", "Try Demo", "Live Demo",
    "Interactive Demo"), but the template this view used to render
    (``public_app/demo.html``) does not exist, so every one of those links
    answered HTTP 500. A visitor who clicks "Try Demo" must land on something
    that shows the product, so the route forwards to ``/demos/``.

    A temporary (302) redirect on purpose: ``/demo/`` is the reserved entry
    for the guided demo tour, which will replace this redirect.
    """
    return redirect("public_app:demos")


# EOF
