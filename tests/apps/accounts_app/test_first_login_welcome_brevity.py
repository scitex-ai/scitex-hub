#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The first-login welcome is short, has ONE button and names storage by tier.

Operator onboarding review (2026-12-05, new account on prod): the welcome was
far too wordy and showed an internal device name next to the storage size.
Contract: a short headline, at most three very short points, ONE primary button
(Create project), Import as a secondary link, storage as "<GB> GB <tier>
storage". Global chat handles short guidance on demand.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import settings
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


def test_legacy_progress_does_not_add_a_checklist_to_the_project_choice():
    _context, html = _render(_checklist())
    assert "first-login-action--primary" in html
    assert 'id="first-run-checklist"' not in html


def _new_user(username):
    from django.contrib.auth.models import User

    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="TestPass123!",  # pragma: allowlist secret
    )


class NewAccountHomeTest(TestCase):
    """Home offers the project picker and the apps immediately."""

    def test_home_keeps_the_picker_without_onboarding_cards(self):
        self.client.force_login(_new_user("welcome-once"))
        html = self.client.get("/").content.decode()
        assert "data-first-login-welcome" not in html
        assert "first-login-welcome.css" not in html
        assert "Start with a project" not in html
        assert "launcher-active-project" in html
        assert 'id="launcher-grid"' in html
        assert 'id="first-run-checklist"' not in html
        assert "first-login-checklist" not in html

    @pytest.mark.usefixtures("compiled_catalogs")
    def test_home_panel_lists_the_available_apps_without_developer_hints(self):
        self.client.force_login(_new_user("home-app-guide"))
        home = self.client.get("/")
        expected = {
            tile["name"]
            for tile in home.context["tiles"]
            if tile.get("is_launchable")
            and not tile.get("is_link")
            and not tile.get("is_add_slot")
            and tile["launch_url"].startswith("/")
            and not tile["launch_url"].startswith("//")
        }
        assert len(expected) > 4
        for language, label, description in (
            ("en", "Live Paper", "Trace claims in a paper to the data and code"),
            ("ja", "Live Paper", "論文の主張から根拠のデータやコードをたどる"),
        ):
            self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
            for path in ("/", "/apps/", "/?project=home-app-guide%2Firis"):
                with self.subTest(language=language, path=path):
                    panel = self.client.get(
                        "/chat/",
                        {"embed": "1", "ctx_path": path},
                        HTTP_ACCEPT_LANGUAGE=language,
                    )
                    html = panel.content.decode()
                    guide = html.split("data-page-capabilities", 1)[1].split(
                        "</section>", 1
                    )[0]
                    assert (
                        set(re.findall(r'data-capability-id="([^"]+)"', guide))
                        == expected
                    )
                    assert "sources.json" not in guide
                    assert "first-run-checklist" not in html
                    assert guide.count('target="_top"') == len(expected)
                    assert guide.count('class="page-capabilities-item-text"') == len(
                        expected
                    )
                    if "live-paper" in expected:
                        assert label in guide and description in guide

    @pytest.mark.usefixtures("compiled_catalogs")
    def test_japanese_home_localizes_tile_names_without_changing_edit_data(self):
        self.client.force_login(_new_user("home-tile-labels"))
        for language, label in (("ja", "画像ツール"), ("en", "Image Tools")):
            self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
            html = self.client.get("/", HTTP_ACCEPT_LANGUAGE=language).content.decode()
            assert 'data-label="Image Tools"' in html
            assert f'title="{label}' in html
            assert f'class="launcher-tile-name">{label}<' in html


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
