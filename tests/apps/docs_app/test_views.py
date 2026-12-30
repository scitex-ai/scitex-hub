#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for apps/workspace/docs_app/views.py — the Overview landing page.

Site audit (card hub-site-audit-2-defect-backlog-20260914): /apps/docs/ opened
on "MCP Tools (Local)", a power-user page. A first-time visitor must land on an
overview instead.

The .mo catalogs are gitignored, so the Japanese render test compiles them with
the project's babel-based script first (the compiled_catalogs fixture in
conftest.py).
"""

from __future__ import annotations

import pytest
from django.template.loader import render_to_string
from django.test import Client
from django.utils import translation

from apps.workspace.docs_app._context_builders import build_page_context
from apps.workspace.docs_app.views import DOCS_PAGES, build_docs_context

OVERVIEW_TEMPLATE = "docs_app/docs_overview.html"
JAPANESE_HEADING = "SciTeX Hub へようこそ"


def test_first_docs_page_is_overview():
    # Arrange
    first_page = DOCS_PAGES[0]
    # Act
    slug = first_page["slug"]
    # Assert
    assert slug == "overview"


def test_docs_index_context_defaults_to_overview():
    # Arrange
    request = None
    # Act
    context = build_docs_context(request)
    # Assert
    assert context["active_doc"] == "overview"


@pytest.mark.django_db
def test_overview_content_returns_200():
    # Arrange
    client = Client()
    # Act
    response = client.get("/apps/docs/content/overview/")
    # Assert
    assert response.status_code == 200


def test_overview_renders_japanese_heading_under_ja(compiled_catalogs):
    # Arrange
    context = build_page_context("overview")
    # Act
    with translation.override("ja"):
        html = render_to_string(OVERVIEW_TEMPLATE, context)
    # Assert
    assert JAPANESE_HEADING in html


@pytest.mark.django_db
@pytest.mark.parametrize("slug", ["overview"])
def test_documentation_surfaces_share_provider_architecture_without_legacy_examples(
    slug,
):
    # Arrange
    client = Client()
    # Act
    response = client.get(f"/apps/docs/content/{slug}/")
    html = response.content.decode()
    # Assert
    assert (
        response.status_code,
        "data-interface-architecture" in html,
        "data-interface-catalog" in html,
        "campaignToken" in html,
        "YOUR_TOKEN" in html,
    ) == (200, True, True, False, False)


@pytest.mark.django_db
def test_the_api_page_holds_the_steps_with_this_site_s_mcp_address():
    # Arrange
    client = Client()
    # Act
    html = client.get("/apps/docs/content/web-api/").content.decode()
    # Assert
    assert (
        "http://testserver/api/v1/mcp/few" in html,
        "data-getting-started" in html,
        "This page has moved" in html,
    ) == (True, True, False)


#: Every documentation address that is gone; an address stays valid for good.
OLD_PAGES = (
    "api-getting-started",
    "api-scholar",
    "api-plot",
    "api-stats",
    "api-writer",
    "api-project",
    "api-mcp",
    "api-resources",
    "mcp-tools-https",
)


@pytest.mark.django_db
@pytest.mark.parametrize("view", ["content", "export"])
@pytest.mark.parametrize("slug", OLD_PAGES)
def test_an_old_address_moves_for_good_to_the_page_that_has_it_now(slug, view):
    # Arrange
    client = Client()
    # Act
    first = client.get(f"/apps/docs/{view}/{slug}/")
    then = client.get(first.headers.get("Location", "/none/"))
    # Assert
    assert (first.status_code, first.headers["Location"], then.status_code) == (
        301,
        f"/apps/docs/{view}/web-api/",
        200,
    )


@pytest.mark.django_db
@pytest.mark.parametrize("query", ["API", "MCP", "Getting Started"])
def test_the_search_offers_no_page_that_has_moved(query):
    # Arrange
    from apps.infra.search_app.header_search import search_docs

    # Act
    found = [row["url"].rpartition("#")[2] for row in search_docs(query)]
    # Assert
    assert [slug for slug in found if slug in OLD_PAGES] == []


def test_the_search_finds_the_api_page():
    # Arrange
    from apps.infra.search_app.header_search import search_docs

    # Act
    found = [row["url"].rpartition("#")[2] for row in search_docs("MCP")]
    # Assert
    assert "web-api" in found


@pytest.mark.django_db
def test_the_menu_says_which_old_links_the_api_page_opens():
    # Arrange
    client = Client()
    # Act
    html = client.get("/apps/docs/").content.decode()
    item = html.split('data-doc-slug="web-api"')[1].split(">")[0]
    # Assert
    assert [slug for slug in OLD_PAGES if slug not in item] == []


def test_the_overview_begins_with_the_way_of_a_researcher():
    # Arrange
    html = render_to_string(OVERVIEW_TEMPLATE, build_page_context("overview"))
    # Act
    order = [html.index(part) for part in ('id="start-here"', "data-interface-arch")]
    # Assert
    assert order == sorted(order)
