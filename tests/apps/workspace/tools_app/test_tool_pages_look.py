"""Every tool page shares one look: the same header, stylesheet and root class.

The pattern lives in tools_app/tools/_tool_header.html, _tool_assets.html and
static/tools_app/css/tool-page.css. These tests render each tool page (signed
in, since a few tools sit behind the sign-in) and check the shared parts are
there, so a new or edited tool cannot quietly fall back to its own header.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from apps.workspace.tools_app.urls import urlpatterns

ROOT = Path(__file__).resolve().parents[4]
TEMPLATES = ROOT / "apps/workspace/tools_app/templates/tools_app/tools"
STYLESHEET = ROOT / "apps/workspace/tools_app/static/tools_app/css/tool-page.css"

#: Tool page URL names (API routes and the index are not tool pages).
#: /apps/tools/run-stats/ forwards signed-in users to the Stats app, so its
#: template is checked as a file (below), not rendered.
TOOL_NAMES = sorted(
    p.name
    for p in urlpatterns
    if (p.name or "").startswith("tool_") and p.name != "tool_run_stats"
)

#: Page templates (partials start with "_"; the embed base is not a page).
PAGE_TEMPLATES = sorted(
    p.name
    for p in TEMPLATES.glob("*.html")
    if not p.name.startswith("_") and p.name != "tool_embed_base.html"
)

#: Words that name our internals and must not appear in a tool's one-line lead.
INTERNAL = ("scitex.plt", "matplotlib", "backend", "server", "localhost", ".py")

_TITLE = re.compile(r'<h1 class="stx-tool-title">\s*(.*?)\s*</h1>', re.S)
_LEAD = re.compile(r'<p class="stx-tool-lead">\s*(.*?)\s*</p>', re.S)


@pytest.fixture
def signed_in(django_user_model):
    user = django_user_model.objects.create_user(
        username="tools-look", email="tools-look@example.com", password="x-Unused-1"
    )
    client = Client()
    client.force_login(user)
    return client


def _get(client, name, embed=False):
    response = client.get(reverse(f"tools_app:{name}"), {"embed": "1"} if embed else {})
    assert response.status_code == 200, name
    return response.content.decode()


def test_the_tool_list_is_not_empty():
    # Arrange
    expected_at_least = 25
    # Act
    count = len(TOOL_NAMES)
    # Assert
    assert count >= expected_at_least


@pytest.mark.django_db
@pytest.mark.parametrize("name", TOOL_NAMES)
def test_each_tool_page_has_the_shared_header_once(signed_in, name):
    # Arrange
    html = _get(signed_in, name)
    # Act
    titles = _TITLE.findall(html)
    # Assert
    assert len(titles) == 1 and titles[0]


@pytest.mark.parametrize("path", PAGE_TEMPLATES)
def test_each_tool_template_includes_the_shared_header_once(path):
    # Arrange
    text = (TEMPLATES / path).read_text(encoding="utf-8")
    # Act
    count = text.count('{% include "tools_app/tools/_tool_header.html"')
    # Assert
    assert count == 1


@pytest.mark.parametrize("path", PAGE_TEMPLATES)
def test_each_tool_template_loads_the_shared_assets_after_its_own_styles(path):
    # Arrange
    text = (TEMPLATES / path).read_text(encoding="utf-8")
    head = text[: text.index("{% block content %}")]
    # Act
    shared = head.find('{% include "tools_app/tools/_tool_assets.html"')
    last_style = head.rfind("</style>")
    # Assert
    assert shared > last_style


@pytest.mark.django_db
@pytest.mark.parametrize("name", TOOL_NAMES)
def test_each_tool_page_root_carries_the_shared_class(signed_in, name):
    # Arrange
    html = _get(signed_in, name)
    # Act
    root = re.search(r'<div class="[^"]*\bstx-tool\b[^"]*"', html)
    # Assert
    assert root is not None


@pytest.mark.django_db
@pytest.mark.parametrize("name", TOOL_NAMES)
def test_each_lead_is_short_and_free_of_internal_names(signed_in, name):
    # Arrange
    html = _get(signed_in, name)
    # Act
    lead = (_LEAD.search(html) or [None, ""])[1]
    found = [word for word in INTERNAL if word in lead.lower()]
    # Assert
    assert (bool(lead), len(lead) <= 60, found) == (True, True, [])


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["tool_merge_pdf", "tool_generate_password"])
def test_the_back_link_shows_only_outside_the_tools_list(signed_in, name):
    # Arrange
    back = 'class="stx-tool-back"'
    # Act
    standalone = back in _get(signed_in, name)
    embedded = back in _get(signed_in, name, embed=True)
    # Assert
    assert (standalone, embedded) == (True, False)


def test_no_tool_template_keeps_its_own_header_markup():
    # Arrange
    old = ('class="tool-header"', 'class="tool-breadcrumb"', 'class="tool-title"')
    # Act
    found = [
        p.name
        for p in TEMPLATES.glob("*.html")
        if any(marker in p.read_text(encoding="utf-8") for marker in old)
    ]
    # Assert
    assert found == []


def test_the_stylesheet_uses_tokens_not_colour_literals():
    # Arrange
    css = STYLESHEET.read_text(encoding="utf-8")
    # Act
    literals = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", css)
    # Assert
    assert literals == []


def test_the_qr_page_does_not_load_the_missing_browser_build():
    # Arrange
    text = (TEMPLATES / "generate-qr.html").read_text(encoding="utf-8")
    # Act
    broken = "qrcode@1.5.3/build/" in text
    # Assert
    assert broken is False


@pytest.mark.django_db
def test_the_tools_list_shows_every_tool_as_a_card(signed_in):
    # Arrange
    html = signed_in.get(reverse("tools_app:tools")).content.decode()
    # Act
    cards = re.findall(r'class="tools-home-card" href="#([a-z0-9-]+)"', html)
    nav = re.findall(r'data-tool-slug="([a-z0-9-]+)"', html)
    # Assert
    assert cards and sorted(set(cards)) == sorted(set(nav))


@pytest.mark.django_db
@pytest.mark.parametrize("name", TOOL_NAMES)
def test_no_panel_heading_repeats_the_tool_name(signed_in, name):
    # Arrange
    html = _get(signed_in, name)
    title = _TITLE.search(html).group(1)
    # Act
    headings = re.findall(r"class=\"panel-header\">\s*([^<]+?)\s*<", html)
    # Assert
    assert title not in headings


@pytest.mark.parametrize("path", PAGE_TEMPLATES)
def test_pages_with_their_own_script_opt_into_the_dead_click_check(path):
    # Arrange
    text = (TEMPLATES / path).read_text(encoding="utf-8")
    inline = len(re.findall(r"^\s*<script>\s*$", text, re.M)) == 1
    # Act
    opted = ("data-stx-needs-js" in text, "data-stx-ready" in text)
    # Assert
    assert opted == ((True, True) if inline else opted)
