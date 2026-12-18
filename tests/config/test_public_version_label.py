"""Visible version labels follow the release stage, not the PEP 440 suffix.

The product stage (alpha/beta/stable) comes from SCITEX_HUB_RELEASE_STAGE. The
package version's pre-release segment (``0.22.0a8``) is a build detail; showing
it beside a "Beta" notice reads as "alpha" to visitors. Visible labels show
``v0.22``; the exact build stays in the footer's small text, tooltips and data
attributes for support.
"""

from __future__ import annotations

import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest
from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import RequestFactory, override_settings
from django.utils import translation

from config.package_metadata import public_version

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BUILD = "0.22.0a8"
HEADER = "global_base_partials/global_header.html"
FOOTER = "global_base_partials/global_footer.html"


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    """Compile the real .po catalogs (*.mo is gitignored), as test_i18n_landing does."""
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    result = subprocess.run(
        [sys.executable, str(script)], cwd=PROJECT_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()
    yield


@pytest.fixture
def installed_build(tmp_path):
    """A real dist-info for the pinned build, found first on sys.path."""
    dist = tmp_path / f"scitex_hub-{BUILD}.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: scitex-hub\nVersion: {BUILD}\nSummary: Hub\n\n"
    )
    sys.path.insert(0, str(tmp_path))
    yield BUILD
    sys.path.remove(str(tmp_path))


class _TextOf(HTMLParser):
    """Collect the visible text and attributes of the one element with a CSS class."""

    def __init__(self, css_class):
        super().__init__()
        self.css_class = css_class
        self.depth = 0
        self.attrs = {}
        self.text = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.depth:
            self.depth += 1
        elif self.css_class in (attrs.get("class") or "").split():
            self.depth = 1
            self.attrs = attrs

    def handle_endtag(self, tag):
        if self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.depth:
            self.text += data


def _element(html, css_class):
    parser = _TextOf(css_class)
    parser.feed(html)
    return " ".join(parser.text.split()), parser.attrs


def _render(template, stage, language):
    request = RequestFactory().get("/landing/")
    request.user = AnonymousUser()
    request.session = {}
    context = {
        "request": request,
        "user": request.user,
        "SCITEX_HUB_VERSION": BUILD,
        "SCITEX_HUB_PUBLIC_VERSION": public_version(BUILD),
        "SCITEX_FAVICON": "favicon.svg",
        "SCITEX_FAVICON_DARK": "favicon.svg",
        "CONTACT_EMAIL": "info@scitex.ai",
    }
    with (
        override_settings(SCITEX_HUB_RELEASE_STAGE=stage),
        translation.override(language),
    ):
        return render_to_string(template, context)


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("0.22.0a8", "0.22"),
        ("0.22.0b1", "0.22"),
        ("0.22.0rc2", "0.22"),
        ("1.3.4", "1.3"),
        ("1.3.4.post1", "1.3"),
        ("unknown", "unknown"),
    ],
)
def test_public_version_is_the_release_series(version, expected):
    # Arrange
    raw = version
    # Act
    shown = public_version(raw)
    # Assert
    assert shown == expected


def test_header_label_shows_release_series_without_prerelease_suffix(installed_build):
    # Arrange
    html = _render(HEADER, "beta", "en")
    # Act
    visible, _ = _element(html, "header-hub-version")
    # Assert
    assert visible == "SciTeX® Cloud v0.22"


def test_header_keeps_exact_build_in_data_attribute(installed_build):
    # Arrange
    html = _render(HEADER, "beta", "en")
    # Act
    _, attrs = _element(html, "header-hub-version")
    # Assert
    assert attrs["data-package-version"] == installed_build


def test_header_keeps_exact_build_in_tooltip(installed_build):
    # Arrange
    html = _render(HEADER, "beta", "en")
    # Act
    _, attrs = _element(html, "header-hub-version")
    # Assert
    assert f"v{installed_build}" in attrs["title"]


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", f"Beta · v0.22 · build {BUILD}"),
        ("ja", f"ベータ版 · v0.22 · ビルド {BUILD}"),
    ],
)
def test_footer_names_stage_series_and_build(language, expected):
    # Arrange
    html = _render(FOOTER, "beta", language)
    # Act
    visible, _ = _element(html, "footer-version")
    # Assert
    assert visible == expected


def test_footer_carries_exact_build_attribute():
    # Arrange
    html = _render(FOOTER, "beta", "en")
    # Act
    _, attrs = _element(html, "footer-version")
    # Assert
    assert attrs["data-build"] == BUILD


def test_footer_omits_the_stage_word_when_stable():
    # Arrange
    html = _render(FOOTER, "stable", "en")
    # Act
    visible, _ = _element(html, "footer-version")
    # Assert
    assert visible == f"v0.22 · build {BUILD}"
