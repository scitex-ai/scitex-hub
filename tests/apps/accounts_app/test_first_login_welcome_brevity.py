#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The first-login welcome is short, has ONE button and names storage by tier.

Operator onboarding review (2026-12-05, new account on prod): the welcome was
far too wordy and showed an internal device name next to the storage size.
Contract: a short headline, at most three very short points, ONE primary button
(Create project), Import as a secondary link, storage as "<GB> GB <tier>
storage" and the Getting-started checklist inside the same card.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from django.template.loader import render_to_string
from django.test import TestCase
from django.utils import translation

_REPO_ROOT = Path(__file__).resolve().parents[3]
STORAGE_TIERS = ("Hot", "Warm", "Cool", "Cold")


def _render(extra=None):
    from apps.infra.accounts_app.onboarding import first_login_context

    context = first_login_context()
    context.update(extra or {})
    return context, render_to_string("onboarding/first_login_welcome.html", context)


def _points(html):
    return [
        re.sub(r"<[^>]+>", " ", item).split()
        for item in re.findall(r"<li>(.*?)</li>", html, flags=re.S)
    ]


def _checklist():
    return {
        "first_run": {
            "steps": [
                {
                    "number": 1,
                    "key": "create_project",
                    "label": "Create your first project",
                    "done": False,
                    "url": "/apps/getting-started/create_project/",
                }
            ],
            "done_count": 0,
            "total_count": 1,
            "is_collapsed": False,
            "storage_key": "scitex.firstRun.open.test",
        }
    }


def test_the_welcome_states_at_most_three_points():
    # Arrange
    _context, html = _render()
    # Act
    points = _points(html)
    # Assert
    assert 1 <= len(points) <= 3


def test_every_welcome_point_is_a_few_words():
    # Arrange
    _context, html = _render()
    # Act
    longest = max(len(words) for words in _points(html))
    # Assert
    assert longest <= 5


def test_the_welcome_has_exactly_one_button():
    # Arrange
    _context, html = _render()
    # Act
    buttons = re.findall(r'class="first-login-action[ "]', html)
    # Assert
    assert len(buttons) == 1


def test_the_one_button_is_create_project():
    # Arrange
    _context, html = _render()
    # Act
    primary = re.search(r'<a class="[^"]*first-login-action--primary"[^>]*>', html)
    # Assert
    assert 'data-action="create-project"' in primary.group(0)


def test_import_is_a_secondary_link_to_the_import_tab():
    # Arrange
    _context, html = _render()
    # Act
    link = re.search(r'<a class="first-login-link"[^>]*>', html)
    # Assert
    assert 'href="/new/?type=import"' in link.group(0)


def test_the_long_explanations_are_gone():
    # Arrange
    _context, html = _render()
    # Act
    leftovers = [
        text
        for text in ("first-login-lead", "first-login-hint", "primary path", "not RAM")
        if text in html
    ]
    # Assert
    assert leftovers == []


def test_storage_is_named_by_size_and_tier():
    # Arrange
    from apps.infra.public_app.plan_facts import free_storage_gb

    context, html = _render()
    # Act
    expected = f"{free_storage_gb()} GB {context['storage_tier']} storage"
    # Assert
    assert expected in html


def test_the_storage_tier_comes_from_the_public_tier_vocabulary():
    # Arrange
    from apps.infra.accounts_app.onboarding import first_login_context

    # Act
    tier = first_login_context()["storage_tier"]
    # Assert
    assert tier in STORAGE_TIERS


def test_the_welcome_names_no_storage_device():
    # Arrange
    _context, html = _render()
    # Act
    device = re.search(r"(?i)\bnas-?\d|compute-\d|scitex-nas", html)
    # Assert
    assert device is None


def test_the_checklist_renders_inside_the_welcome_once():
    # Arrange
    _context, html = _render(_checklist())
    # Act
    count = html.count('id="first-run-checklist"')
    # Assert
    assert count == 1


def test_the_checklist_follows_the_primary_button():
    # Arrange
    _context, html = _render(_checklist())
    # Act
    order = html.index("first-login-action--primary") < html.index(
        'id="first-run-checklist"'
    )
    # Assert
    assert order is True


def _new_user(username):
    from django.contrib.auth.models import User

    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="TestPass123!",  # pragma: allowlist secret
    )


class NewAccountHomeTest(TestCase):
    """Home for a brand-new account: ONE onboarding surface, not two cards."""

    def test_home_shows_the_checklist_exactly_once(self):
        # Arrange
        self.client.force_login(_new_user("welcome-once"))
        # Act
        html = self.client.get("/").content.decode()
        # Assert
        assert html.count('id="first-run-checklist"') == 1

    def test_home_puts_the_checklist_inside_the_welcome(self):
        # Arrange
        self.client.force_login(_new_user("welcome-inside"))
        # Act
        html = self.client.get("/").content.decode()
        # Assert
        assert re.search(
            r'data-first-login-welcome="true".*?first-login-checklist.*?id="first-run-checklist"',
            html,
            flags=re.S,
        )


@pytest.fixture(name="compiled_catalogs")
def _compiled_catalogs():
    script = _REPO_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    subprocess.run([sys.executable, str(script)], cwd=_REPO_ROOT, check=True)
    translation.trans_real._translations.clear()
    yield
    translation.trans_real._translations.clear()


def test_the_welcome_renders_in_japanese(compiled_catalogs):
    # Arrange
    from apps.infra.accounts_app.onboarding import first_login_context

    context = first_login_context()
    # Act
    with translation.override("ja"):
        html = render_to_string("onboarding/first_login_welcome.html", context)
    # Assert
    assert "プロジェクトから始めましょう" in html


# EOF
