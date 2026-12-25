#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Guards for the upstream scitex-writer mount (card
hub-mount-writer-django-app-20260707).

The ``scitex_writer._django`` app must be installed under the explicit
``WriterEditorConfig`` path (a bare module entry falls back to app label
``_django`` and collides with ``figrecipe._django``'s identical fallback).

THE RAW ``/writer/`` URL MOUNT IS GONE ON PURPOSE (card
sec-working-dir-passthrough-family, SITE 3). It used to be
``path("writer/", include("scitex_writer._django.urls"))`` — the package's own
urlconf, mounted with NO ``@login_required``, NO CSRF, and honouring a
caller-supplied ``?working_dir=``, i.e. an UNAUTHENTICATED arbitrary-path
directory read. It was verified leaking on production
(``GET /writer/api/files?working_dir=/tmp`` -> 200, directory listing) and was
tourniqueted at the edge with an nginx ``return 403`` while the code fix landed.

An nginx rule is a mitigation, not a guard: it lives outside the application,
so it protects exactly one deployment and neither dev nor staging (which run no
nginx at all). Removing the mount in code is the actual fix, and the assertions
below are what keep it removed. The legitimate, login-gated writer lives at
``/apps/writer/`` and is unaffected.

THE nginx TOURNIQUET IS NOW GONE (2026-08-17). ``location /writer/ { return
403; }`` was deleted from deployment/docker/common/nginx/nginx_prod.conf. It
was not merely dead: it sat IN FRONT of the legacy 301 that this repo promises
(config/urls_legacy_redirects.py, ``LEGACY_APP_NAMES`` contains "writer"), so
every surviving ``/writer/`` link answered 403 instead of taking the reader to
the working app. ``TestLegacyWriterPrefixRedirects`` below pins the redirect
that the block was intercepting, so the removal is asserted rather than
assumed — and so nothing re-adds a blanket 403 without a red test.
"""

from importlib.util import find_spec

import pytest
from django.test import Client

_WRITER_INSTALLED = find_spec("scitex_writer") is not None


@pytest.mark.skipif(not _WRITER_INSTALLED, reason="scitex-writer not installed")
def test_writer_app_installed_via_explicit_appconfig_path():
    # Arrange
    from django.conf import settings

    # Act
    entry_present = (
        "scitex_writer._django.apps.WriterEditorConfig" in settings.INSTALLED_APPS
    )

    # Assert
    assert entry_present is True


def test_writer_root_url_does_not_reach_the_raw_upstream_namespace():
    # Arrange: /writer/ must NOT resolve into the package's own urlconf. It now
    # falls through to the legacy redirect (config/urls_legacy_redirects.py,
    # LEGACY_APP_NAMES contains "writer"), which is a plain RedirectView and
    # carries no view_name in the "writer:" namespace.
    from django.urls import Resolver404, resolve

    # Act
    try:
        view_name = resolve("/writer/").view_name
    except Resolver404:
        view_name = ""

    # Assert
    assert not view_name.startswith("writer:")


def test_raw_scitex_writer_urlconf_is_mounted_only_at_the_apps_route():
    # Arrange: the security invariant itself — the package urlconf may be
    # mounted ONLY by the generic plugin mount at /apps/writer/ (login-gated
    # by the leaf manifest; the leaf authorizes every request through
    # scitex_sdk.host). Asserted against the RESOLVED urlconf, so a re-add
    # under any other prefix (or via a second include) is caught.
    from django.urls import get_resolver

    def _mounts(patterns, prefix=""):
        # ``urlconf_name`` is a module for ``include("a.b.urls")``, a plain str
        # in some paths, and a LIST of patterns for ``include([...])`` or a
        # namespace tuple. Only the first two name a module; a list is not
        # hashable and has no __name__, so yield nothing for it and rely on the
        # recursion below to walk what it contains.
        for entry in patterns:
            nested = getattr(entry, "url_patterns", None)
            if nested is None:
                continue
            here = prefix + str(entry.pattern)
            raw = getattr(entry, "urlconf_name", None)
            name = getattr(raw, "__name__", None)
            if name is None and isinstance(raw, str):
                name = raw
            if name == "scitex_writer._django.urls":
                yield here
            yield from _mounts(nested, here)

    # Act
    mounted = sorted(set(_mounts(get_resolver().url_patterns)))

    # Assert
    assert mounted == (["apps/writer/"] if _WRITER_INSTALLED else [])


@pytest.mark.skipif(not _WRITER_INSTALLED, reason="scitex-writer not installed")
def test_figure_thumbnail_url_resolves_once_under_the_hub_mount(tmp_path):
    # Arrange: a manuscript figure with media, listed through the hub's
    # /apps/writer/ mount. The browser joins the page's api_base with the
    # thumbnail_url the list returns. A url that already carries the mount
    # becomes /apps/writer//apps/writer/api/thumbnail, which the leaf's
    # catch-all accepts and then answers 404 (beta review 2026-12-15).
    import json
    from urllib.parse import urlsplit

    from django.test import RequestFactory
    from django.urls import resolve
    from scitex_writer._django.handlers.media import handle_figures
    from scitex_writer._django.services import ProjectState

    from config.context_processors import writer_api_base

    media = tmp_path / "01_manuscript" / "contents" / "figures" / "caption_and_media"
    media.mkdir(parents=True)
    (media / "01_demo.tex").write_text("\\label{fig:demo}\n", encoding="utf-8")
    (media / "01_demo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    page = RequestFactory().get("/apps/writer/")
    listing = RequestFactory().get("/apps/writer/api/figures")
    api_base = writer_api_base(page)["api_base"]

    # Act
    response = handle_figures(listing, ProjectState(project_dir=tmp_path))
    thumbnail_url = json.loads(response.content)["figures"][0]["thumbnail_url"]
    match = resolve(urlsplit(api_base + thumbnail_url).path)

    # Assert
    assert match.kwargs.get("endpoint") == "api/thumbnail"


@pytest.mark.django_db
class TestLegacyWriterPrefixRedirects:
    """What the removed nginx ``location /writer/ { return 403; }`` blocked.

    The block guarded a mount that no longer exists, and in doing so it broke
    the thing that replaced it. These assert the replacement behaviour in
    Django, where it is checked on every push rather than on whoever next
    reads an nginx conf.
    """

    def test_legacy_writer_prefix_is_a_permanent_redirect(self):
        # Arrange
        http = Client()
        # Act
        response = http.get("/writer/")
        # Assert
        assert response.status_code == 301

    def test_legacy_writer_prefix_redirects_to_the_gated_apps_mount(self):
        # Arrange — a 301 to the wrong place would still be a 301
        http = Client()
        # Act
        response = http.get("/writer/")
        # Assert
        assert response.headers["Location"] == "/apps/writer/"

    def test_legacy_writer_api_path_is_not_served(self):
        # Arrange — the exact probe that leaked before the mount was removed.
        # ``follow=True`` because APPEND_SLASH 301s this to /writer/api/files/
        # first; asserting on the un-followed response would pin the redirect
        # rather than the outcome, and a redirect is not an answer.
        http = Client()
        # Act
        response = http.get("/writer/api/files", {"working_dir": "/tmp"}, follow=True)
        # Assert — no handler answers under the legacy prefix any more
        assert response.status_code == 404
