#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: /home/ywatanabe/proj/scitex-hub/apps/docs_app/urls.py

from django.urls import path
from django.views.generic import RedirectView

from apps.infra.public_app.views import api as public_api
from apps.infra.public_app.views import api_reference

from . import views

app_name = "docs_app"

urlpatterns = [
    # Documentation landing page
    path("", views.docs_index, name="index"),
    # Fragment content for workspace partial (AJAX)
    path("content/<slug:slug>/", views.docs_content, name="content"),
    # Export documentation as Markdown
    path("export/<slug:slug>/", views.docs_export, name="export"),
    path("export-batch/", views.docs_export_batch, name="export_batch"),
    # Python package documentation (scitex PyPI)
    path("python/", views.docs_python, name="python"),
    # JSON API — public package metadata for sidebar components
    path("api/packages/", views.api_packages, name="api_packages"),
    # REST API documentation
    path("api/", views.docs_api, name="api"),
    # The API reference is reachable here too, so its machine-readable
    # catalogue is as well (relative "catalog.json" links resolve under this
    # prefix). Same views as /docs/api/... and /docs/web-api/...; listed
    # before the generic "<module>/<page>" route, which would read "api" as a
    # Sphinx module.
    path("api/catalog.json", api_reference.api_catalog_json, name="api_catalog"),
    path(
        "api/<str:distribution>/catalog.json",
        api_reference.api_catalog_json,
        name="api_section_catalog",
    ),
    path("web-api/catalog.json", public_api.api_docs_catalog, name="web_api_catalog"),
    # Raw Sphinx HTML for iframe embedding (no Django template wrapping)
    path("sphinx/<str:module>/", views.sphinx_raw, name="sphinx_raw"),
    # A package root without its trailing slash must reach the route above.
    # Without this, the generic "<module>/<page>" route below captures it as
    # module="sphinx", which resolves to no documentation and answers 503.
    path(
        "sphinx/<str:module>",
        RedirectView.as_view(
            pattern_name="docs_app:sphinx_raw", permanent=True, query_string=True
        ),
        name="sphinx_raw_root",
    ),
    path("sphinx/<str:module>/<path:page>", views.sphinx_raw, name="sphinx_raw_page"),
    # Serve specific documentation pages (for Sphinx assets)
    path("<str:module>/<path:page>", views.docs_page, name="page"),
]

# EOF
