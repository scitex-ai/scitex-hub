#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Literature search answers at the successor the legacy endpoint announces.

The legacy keyless ``GET /api/v1/scholar/search/`` sends ``Link:
rel=successor-version`` naming ``/api/v1/scholar/papers``. That successor is
scitex-scholar's own ``scholar.papers.list`` operation, mounted generically;
the hub only opens it to anonymous callers in its public tier, under a
profile long enough for a search that waits on external databases.
"""

from __future__ import annotations

from django.conf import settings
from django.core.cache import caches
from django.test import Client
from django.urls import resolve

SUCCESSOR = "/api/v1/scholar/papers"


def _scholar_operation(verb):
    from scitex_sdk.app.api_ops import operations
    from scitex_sdk.app.api_serve import admitted_plugins

    plugin = next(p for _ref, p in admitted_plugins() if p.id == "scholar")
    return next(op for op in operations(plugin) if op.verb == verb)


def test_the_legacy_search_names_a_successor_that_resolves():
    # Arrange
    legacy = next(
        entry
        for entry in settings.SCITEX_API_DEPRECATIONS
        if "scholar" in entry["pattern"]
    )
    # Act
    match = resolve(legacy["successor"])
    # Assert
    assert (legacy["successor"], match.url_name) == (
        SUCCESSOR,
        "api-scholar_papers_list",
    )


def test_bibtex_enrichment_is_mounted_as_a_v1_write():
    # Arrange
    path = "/api/v1/scholar/bibtex-entries/enrich"
    # Act
    match = resolve(path)
    # Assert
    assert match.url_name == "api-scholar_bibtex_entries_enrich"


def test_anonymous_search_stays_open_under_the_search_profile():
    # Arrange
    from scitex_sdk.app.api_tier import PublicTier

    tier = PublicTier(settings.SCITEX_API_PUBLIC_TIER)
    # Act
    entry = tier.entry(_scholar_operation("list"))
    # Assert
    assert (entry.requires, entry.limits.name, entry.limits.wall_seconds) == (
        None,
        "scholar-search",
        20.0,
    )


def test_bibtex_enrichment_is_not_open_to_anonymous_callers():
    # Arrange
    from scitex_sdk.app.api_tier import PublicTier

    tier = PublicTier(settings.SCITEX_API_PUBLIC_TIER)
    # Act
    entry = tier.entry(_scholar_operation("enrich"))
    # Assert
    assert entry is None


def test_an_anonymous_search_without_a_query_is_a_400_problem(db):
    # Arrange: the call passes authentication and fails on its input,
    # so no external database is queried
    caches["default"].clear()
    # Act
    response = Client().get(SUCCESSOR)
    # Assert
    assert (response.status_code, response["Content-Type"]) == (
        400,
        "application/problem+json",
    )
