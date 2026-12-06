"""A Vite entry that cannot be served is loud for users AND for admins.

In production the tag used to print ``console.error(...)`` into the page and
nothing else, so the page silently did nothing (the password page on an
iPhone, operator 2026-12-06). Now it renders a hidden ``data-stx-load-error``
marker, which the load-error banner shows to the user, and it logs an ERROR,
which the error store groups and alerts on.
"""

from __future__ import annotations

import json
import logging

import pytest
from django.test import override_settings

from apps.infra.public_app.templatetags import vite

MARKER = 'data-stx-load-error="missing-entry"'


@pytest.fixture
def empty_build(settings, tmp_path):
    """A real, empty built manifest: every platform entry is missing."""
    manifest = tmp_path / "staticfiles" / "vite" / ".vite" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({}), encoding="utf-8")
    (tmp_path / "apps").symlink_to(settings.BASE_DIR / "apps")
    settings.BASE_DIR = tmp_path
    settings.DEBUG = False
    settings.VITE_USE_BUILD = True


def test_a_dev_app_entry_in_production_renders_the_marker_and_logs(caplog):
    # Arrange
    caplog.set_level(logging.ERROR, logger=vite.__name__)
    # Act
    with override_settings(DEBUG=False):
        html = vite.vite_script("someones_dev_app/main")
    # Assert
    assert (MARKER in html, "someones_dev_app/main" in html, bool(caplog.records)) == (
        True,
        True,
        True,
    )


def test_a_platform_entry_missing_from_the_build_renders_the_marker_and_logs(
    empty_build, caplog
):
    # Arrange
    caplog.set_level(logging.ERROR, logger=vite.__name__)
    # Act
    html = vite.vite_script("shared/utils/theme-switcher")
    # Assert
    assert (MARKER in html, caplog.records[-1].levelno) == (True, logging.ERROR)


def test_a_missing_css_entry_renders_the_marker_and_logs(empty_build, caplog):
    # Arrange
    caplog.set_level(logging.ERROR, logger=vite.__name__)
    # Act
    html = vite.vite_css("shared/utils/theme-switcher")
    # Assert
    assert (MARKER in html, caplog.records[-1].levelno) == (True, logging.ERROR)


def test_the_marker_is_hidden_and_prints_no_script(empty_build):
    # Arrange
    entry = "shared/utils/theme-switcher"
    # Act
    html = vite.vite_script(entry)
    # Assert
    assert (html.startswith("<template "), "<script" in html) == (True, False)


@pytest.mark.django_db
def test_the_page_carries_the_banner_bootstrap_and_its_strings(client):
    # Arrange
    url = "/apps/tools/merge-pdf/"
    # Act
    html = client.get(url).content.decode()
    # Assert
    assert (
        "window.__stxLoadErrors" in html,
        'id="stx-load-error-strings"' in html,
        html.index("window.__stxLoadErrors") < html.index("<link"),
    ) == (True, True, True)


@pytest.mark.django_db
def test_the_banner_text_reads_in_japanese(client, settings, compiled_catalogs):
    # Arrange
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = "ja"
    # Act
    html = client.get("/apps/tools/merge-pdf/").content.decode()
    # Assert
    assert (
        'data-message="このページの一部を読み込めませんでした。"' in html,
        'data-reload="再読み込み"' in html,
    ) == (True, True)
