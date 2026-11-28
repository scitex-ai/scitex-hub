#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The anonymous, CSRF-exempt /api/stats/* and /api/plot/ copies are gone.

API contract v1 migration rows 59-67 (scitex-sdk
docs/design/api-contract-v1/04-migration.md): their successors are
/api/v1/stats/* and /api/v1/figrecipe/figures/render, served by scitex-sdk
from the leaf packages. A removed path must not run a calculation or render
a figure; it falls through to the Hub's ordinary 404.

Real URLconf, real client, real database; nothing is mocked.
"""

from __future__ import annotations

import importlib.util
import json
import re

import pytest
from django.test import Client
from django.urls import Resolver404, resolve

from config.api_surface import LEGACY_DEPRECATIONS, read_allowlist

REMOVED_PATHS = (
    "/api/stats/calculate/",
    "/api/stats/describe/",
    "/api/stats/recommend/",
    "/api/stats/effect-size/",
    "/api/stats/posthoc/",
    "/api/stats/power/",
    "/api/stats/correct/",
    "/api/stats/flowchart/",
    "/api/stats/plot/",
    "/api/plot/",
)

REMOVED_MODULES = (
    "apps.infra.public_app.api_stats",
    "apps.infra.public_app.api_stats_advanced",
    "apps.infra.public_app.api_stats_helpers",
    "apps.infra.public_app.api_plot",
    "apps.infra.public_app.api_plot_helpers",
)

TTEST_BODY = json.dumps(
    {"test_name": "ttest_ind", "data": [1, 2, 3, 4, 5], "data2": [2, 3, 4, 5, 6]}
)


def _resolved_module(path: str) -> str:
    try:
        match = resolve(path)
    except Resolver404:
        return ""
    return match.func.__module__


@pytest.mark.django_db
@pytest.mark.parametrize("path", REMOVED_PATHS)
def test_a_removed_legacy_path_answers_404_to_a_post(path):
    # Arrange
    client = Client()
    # Act
    response = client.post(path, data=TTEST_BODY, content_type="application/json")
    # Assert
    assert response.status_code == 404


@pytest.mark.django_db
def test_a_removed_quick_plot_url_answers_404():
    # Arrange
    client = Client()
    # Act
    response = client.get("/api/plot/?kind=line&x=1,2,3&y=1,4,9")
    # Assert
    assert response.status_code == 404


@pytest.mark.parametrize("path", REMOVED_PATHS)
def test_a_removed_legacy_path_no_longer_reaches_a_public_app_view(path):
    # Arrange
    removed_owner = "apps.infra.public_app."
    # Act
    owner = _resolved_module(path)
    # Assert
    assert not owner.startswith(removed_owner), f"{path} still resolves to {owner}"


@pytest.mark.parametrize("module", REMOVED_MODULES)
def test_the_legacy_stats_and_plot_view_modules_are_deleted(module):
    # Arrange
    name = module
    # Act
    spec = importlib.util.find_spec(name)
    # Assert
    assert spec is None


def test_the_allowlist_no_longer_lists_stats_or_plot():
    # Arrange
    allowed = read_allowlist()
    # Act
    leftovers = sorted(r for r in allowed if re.match(r"api/(stats|plot)/", r))
    # Assert
    assert leftovers == []


@pytest.mark.parametrize("path", REMOVED_PATHS)
def test_no_deprecation_family_still_announces_a_removed_path(path):
    # Arrange
    patterns = [entry["pattern"] for entry in LEGACY_DEPRECATIONS]
    # Act
    matching = [p for p in patterns if re.search(p, path)]
    # Assert
    assert matching == []


@pytest.mark.parametrize("path", ("/api/docx2tex/", "/api/read-image-metadata/"))
def test_the_kept_research_tool_routes_stay_announced_as_deprecated(path):
    # Arrange
    patterns = [entry["pattern"] for entry in LEGACY_DEPRECATIONS]
    # Act
    matching = [p for p in patterns if re.search(p, path)]
    # Assert
    assert len(matching) == 1
