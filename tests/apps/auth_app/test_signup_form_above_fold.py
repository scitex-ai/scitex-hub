#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Signup keeps the form above the fold: one short plan line, story collapsed.

First-researcher journey 2026-12-06 (card
hub-journey-signup-pricing-wall-phone-20261206): at 390 px the full plan
paragraph pushed the form below the fold. The page now shows one short line
and keeps the SSOT plan story inside a closed <details>.
"""

from __future__ import annotations

import re

import pytest
from django.test import Client
from django.utils import translation


def _signup_html(lang: str = "en") -> str:
    client = Client()
    client.cookies["django_language"] = lang
    with translation.override(lang):
        response = client.get("/auth/signup/", HTTP_ACCEPT_LANGUAGE=lang)
    assert response.status_code == 200
    return response.content.decode()


def _plan_note(html: str) -> str:
    match = re.search(
        r'(?s)<details class="signup-plan-note"[^>]*>(.*?)</details>', html
    )
    assert match, "signup page has no collapsed plan note"
    return match.group(0)


@pytest.mark.django_db
def test_plan_story_is_collapsed_behind_one_short_line():
    # Arrange
    html = _signup_html()
    # Act
    note = _plan_note(html)
    summary = re.search(r"(?s)<summary[^>]*>(.*?)</summary>", note).group(1)
    summary_text = " ".join(re.sub(r"<[^>]+>", " ", summary).split())
    # Assert
    assert (
        "open" not in note.split(">", 1)[0],
        summary_text,
        'class="cloud-plan-story"' in note,
    ) == (True, "Free to start, no card needed. Plans", True)


@pytest.mark.django_db
def test_the_form_follows_the_short_line_not_the_plan_story():
    # Arrange
    html = _signup_html()
    # Act
    note_end = html.index("</details>", html.index('class="signup-plan-note"'))
    form_start = html.index("<form", note_end)
    story_outside_note = html.count('class="cloud-plan-story"') - _plan_note(
        html
    ).count('class="cloud-plan-story"')
    # Assert
    assert (form_start > note_end, story_outside_note) == (True, 0)
