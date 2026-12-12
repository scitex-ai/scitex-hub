#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The landing's skills command reads as written, with no doubled word.

Journey 2026-12-06 (card hub-journey-landing-dev-dev-typo-20261206): the
landing showed ``scitex dev dev skills install``, which reads as a typo.
"""

from __future__ import annotations

import pytest
from django.test import Client


@pytest.mark.django_db
def test_landing_skills_command_has_no_doubled_word():
    # Arrange
    client = Client()
    # Act
    html = client.get("/landing/").content.decode()
    # Assert
    assert (
        "scitex dev dev" in html,
        "scitex-dev dev skills install --package scitex-dev" in html,
        "~/.scitex/dev/skills/" in html,
    ) == (False, True, False)
