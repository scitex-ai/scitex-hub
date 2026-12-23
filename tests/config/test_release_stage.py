#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_release_stage.py
"""The Hub's release stage (alpha / beta / stable) is ONE setting.

Operator 2026-12-16: the global header still said "Alpha" after the beta
decision, because the stage was hand-written into several templates. Every
stage label now reads ``settings.SCITEX_HUB_RELEASE_STAGE`` (env
``SCITEX_HUB_RELEASE_STAGE``) through ``config.release_stage``. These tests pin:

* the setting's values and its default;
* every live surface (global header, landing hero, About page) follows it;
* Japanese copy exists (paired with the English control);
* no live template hand-writes a stage word again.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from django.test import Client, override_settings
from django.utils import translation

from config.release_stage import (
    DEFAULT_STAGE,
    STAGES,
    get_release_stage,
    normalize_stage,
)

# The provenance section asks the database whether there is a public example
# paper to show (public_app.templatetags.demo_link).
pytestmark = pytest.mark.django_db

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SURFACES = ["/landing/", "/about/"]


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    """Compile locale/**/*.po -> .mo (msgfmt is absent; see compile_catalogs.py)."""
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    result = subprocess.run(
        [sys.executable, str(script)], cwd=PROJECT_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()
    yield


def _render(path, stage, language="en"):
    client = Client()
    client.cookies["django_language"] = language
    with override_settings(SCITEX_HUB_RELEASE_STAGE=stage):
        return client.get(path).content.decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# The setting
# ---------------------------------------------------------------------------
def test_default_stage_is_beta():
    # Arrange
    expected = "beta"
    # Act
    actual = DEFAULT_STAGE
    # Assert
    assert actual == expected


@pytest.mark.parametrize("raw", [None, ""])
def test_unset_stage_falls_to_the_default(raw):
    # Arrange
    expected = DEFAULT_STAGE
    # Act
    actual = normalize_stage(raw)
    # Assert
    assert actual == expected


@pytest.mark.parametrize(
    "raw, expected", [("alpha", "alpha"), (" Beta ", "beta"), ("STABLE", "stable")]
)
def test_stage_is_normalized(raw, expected):
    # Arrange
    value = raw
    # Act
    actual = normalize_stage(value)
    # Assert
    assert actual == expected


def test_unknown_stage_is_refused():
    # Arrange
    value = "gamma"
    # Act
    call = lambda: normalize_stage(value)  # noqa: E731
    # Assert
    with pytest.raises(ValueError, match="SCITEX_HUB_RELEASE_STAGE"):
        call()


def test_settings_read_the_stage_from_the_environment():
    """Composed in a subprocess so the env var is what the settings module sees."""
    # Arrange
    env = dict(os.environ, SCITEX_HUB_RELEASE_STAGE="alpha")
    env["DJANGO_SETTINGS_MODULE"] = "config.settings.settings_dev"
    code = "from config.settings import settings_dev as s; print('STAGE=' + s.SCITEX_HUB_RELEASE_STAGE)"
    # Act
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    # Assert
    assert "STAGE=alpha" in result.stdout, result.stderr


@pytest.mark.parametrize("stage", ["alpha", "beta"])
def test_pre_release_stages_carry_a_header_line(stage):
    # Arrange
    expected = stage.capitalize()
    # Act
    with override_settings(SCITEX_HUB_RELEASE_STAGE=stage), translation.override("en"):
        copy = get_release_stage()
        line = str(copy["header_line"])
    # Assert
    assert line.startswith(expected)


def test_stable_stage_carries_no_notice():
    # Arrange
    stage = "stable"
    # Act
    with override_settings(SCITEX_HUB_RELEASE_STAGE=stage):
        copy = get_release_stage()
    # Assert
    assert copy["header_line"] is None


def test_every_stage_is_known():
    # Arrange
    expected = ("alpha", "beta", "stable")
    # Act
    actual = STAGES
    # Assert
    assert actual == expected


# ---------------------------------------------------------------------------
# Every live surface follows the one setting
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("path", SURFACES)
def test_beta_stage_header_says_beta(path):
    # Arrange
    expected = "Beta — Features may change. Keep backups."
    # Act
    html = _render(path, "beta")
    # Assert
    assert expected in html


@pytest.mark.parametrize("path", SURFACES)
def test_beta_stage_page_never_says_alpha(path):
    # Arrange
    forbidden = re.compile(r"\bAlpha\b|\bin alpha\b")
    # Act
    html = _render(path, "beta")
    # Assert
    assert not forbidden.search(html)


@pytest.mark.parametrize("path", SURFACES)
def test_alpha_stage_header_still_says_alpha(path):
    """Control: the same pages follow the setting back to alpha."""
    # Arrange
    expected = "Alpha — Features may change. Keep backups."
    # Act
    html = _render(path, "alpha")
    # Assert
    assert expected in html


@pytest.mark.parametrize("path", SURFACES)
def test_stable_stage_renders_no_stage_notice(path):
    # Arrange
    forbidden = 'data-release-stage="'
    # Act
    html = _render(path, "stable")
    # Assert
    assert forbidden not in html


def test_landing_hero_says_beta():
    # Arrange
    expected = "SciTeX® Cloud is in beta."
    # Act
    html = _render("/landing/", "beta")
    # Assert
    assert expected in html


def test_about_notice_says_beta():
    # Arrange
    expected = "Beta Release: Active development. Features may change."
    # Act
    html = _render("/about/", "beta")
    # Assert
    assert expected in html


# ---------------------------------------------------------------------------
# Japanese copy (paired with the English controls above)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "expected",
    [
        "ベータ版 — 仕様変更に備え、バックアップを保管してください。",
        "SciTeX® Cloud はベータ版です。",
    ],
)
def test_beta_stage_renders_japanese(expected):
    # Arrange
    language = "ja"
    # Act
    html = _render("/landing/", "beta", language=language)
    # Assert
    assert expected in html


def test_beta_about_notice_renders_japanese():
    # Arrange
    expected = "ベータリリース: 開発は継続中です。機能は変更される場合があります。"
    # Act
    html = _render("/about/", "beta", language="ja")
    # Assert
    assert expected in html


# ---------------------------------------------------------------------------
# No template hand-writes a stage again
# ---------------------------------------------------------------------------
_HARDCODED_STAGE = re.compile(r"\b(Alpha|Beta)\b|\bin (alpha|beta)\b")
_COMMENTS = re.compile(
    r"\{#.*?#\}|<!--.*?-->|\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}", re.S
)
_ALLOWED = {
    # Historical release notes and the dated roadmap name past milestones.
    "apps/infra/public_app/templates/public_app/release_note.html",
    "apps/infra/public_app/templates/public_app/pages/_roadmap.html",
    # A dated, sent-once notice to users: it states the stage at the time it
    # was sent (and quotes the Terms' beta article), so it must not follow the
    # setting afterwards. New notices are new dated templates.
    "apps/infra/auth_app/templates/auth_app/emails/notice/terms_privacy_2026_12_30.html",
    # A module's own status badge (mod.status), not the Hub's release stage.
    "templates/global_base_partials/module_tab_bar.html",
    # Design-system catalogues demonstrate the badge component itself.
    "apps/workspace/dev_app/templates/dev_app/design_partial/badge.html",
    "apps/workspace/docs_app/templates/docs_app/design_partial/badge.html",
}


def _hardcoded_stage_lines():
    templates = sorted(PROJECT_ROOT.glob("templates/**/*.html")) + sorted(
        PROJECT_ROOT.glob("apps/**/templates/**/*.html")
    )
    for path in templates:
        rel = path.relative_to(PROJECT_ROOT).as_posix()
        if rel in _ALLOWED:
            continue
        text = _COMMENTS.sub("", path.read_text(encoding="utf-8"))
        for line in text.splitlines():
            if _HARDCODED_STAGE.search(line):
                yield f"{rel}: {line.strip()}"


def test_no_live_template_hardcodes_the_release_stage():
    # Arrange
    expected = []
    # Act
    offenders = list(_hardcoded_stage_lines())
    # Assert
    assert offenders == expected, (
        "Stage words belong to config.release_stage (SCITEX_HUB_RELEASE_STAGE)"
    )
