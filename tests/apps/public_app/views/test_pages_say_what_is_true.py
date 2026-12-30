"""Public pages repeat nothing, promise nothing stale and show real versions.

A visitor's review of 2026-12-23 found the philosophy of /about/ twice, a "last
verified" date five months old on /security/ beside protection cards that stayed
English in Japanese, and versions typed by hand on /releases/.
"""

import json
import re
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import pytest
from django.urls import reverse
from django.utils import translation

PROJECT_ROOT = Path(__file__).resolve().parents[4]
SECURITY_STATUS = PROJECT_ROOT / "apps/infra/public_app/data/security_status.json"

pytestmark = pytest.mark.django_db


@pytest.fixture
def compiled_catalogs():
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    subprocess.run([sys.executable, str(script)], cwd=PROJECT_ROOT, check=True)
    translation.trans_real._translations.clear()


def _page(client, name, language="en"):
    cookie = {"HTTP_COOKIE": f"django_language={language}"}
    return client.get(reverse(f"public_app:{name}"), **cookie).content.decode()


def test_about_page_has_each_heading_once(client):
    # Arrange
    html = _page(client, "about")
    # Act
    headings = re.findall(r"<h2>(.*?)</h2>", html)
    # Assert
    assert len(headings) == len(set(headings)) > 0


@pytest.mark.parametrize("stale", ["last verified", "every commit", "<time"])
def test_security_page_shows_no_verification_date(client, stale):
    # Arrange
    html = _page(client, "security")
    # Act
    article = html[html.index('class="sec-page"') : html.index("sec-note-section")]
    # Assert
    assert stale not in article


def test_security_cards_are_in_japanese(client, compiled_catalogs):
    # Arrange
    categories = json.loads(SECURITY_STATUS.read_text(encoding="utf-8"))["categories"]
    english = [text for card in categories for text in card.values()]
    # Act
    html = _page(client, "security", language="ja").replace("&#x27;", "'")
    # Assert
    assert [text for text in english if text in html] == []


@pytest.mark.parametrize("package", ["scitex", "figrecipe", "scitex-writer"])
def test_releases_page_shows_the_installed_version(client, package):
    # Arrange
    installed = version(package)
    # Act
    html = _page(client, "releases")
    # Assert
    assert f'<span class="version-badge">v{installed}</span>' in html


@pytest.mark.parametrize(
    "claim", ["70% less code", "Latest Release", "Total Commits", "MCP tools across"]
)
def test_releases_page_makes_no_claim_without_a_source(client, claim):
    # Arrange
    page = "releases"
    # Act
    html = _page(client, page)
    # Assert
    assert claim not in html


def test_releases_page_sends_the_reader_to_the_current_changelog(client):
    # Arrange
    page = "releases"
    # Act
    html = _page(client, page)
    # Assert
    assert "github.com/scitex-ai/scitex-hub/blob/develop/CHANGELOG.md" in html
