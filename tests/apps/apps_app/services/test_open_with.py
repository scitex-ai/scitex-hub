#!/usr/bin/env python3
"""The "Open with" menu is built from the installed apps' manifest ``opens``.

Real objects only: plugin configs are plain namespaces carrying a manifest
(the shape ``scitex_sdk.app.plugins`` hands the hub), projects are trees under
``tmp_path`` or database rows, and templates are rendered by Django.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from django.contrib.auth.models import AnonymousUser, User
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase

from apps.infra.project_app.models import Project
from apps.workspace.apps_app.services.open_with import (
    OpenWithEntry,
    menu_entries,
    open_with_entries,
)

PASSWORD = "TestPass123!"  # pragma: allowlist secret
MARKER = "results/bundle/claims.json"


def _config(slug, opens, label=None, order=90):
    manifest = {"slug": slug, "label": label or slug.title(), "order": order}
    manifest["icon"] = "fas fa-eye"
    if opens is not None:
        manifest["opens"] = opens
    return SimpleNamespace(name=f"{slug}_pkg", label=slug, manifest=manifest)


def _project_app():
    return _config("reader", {"projects_with": [MARKER, "claims.json"]}, "Reader")


def _file_app():
    return _config(
        "pdfview", {"file_extensions": [".pdf"], "file_param": "file"}, "PDF View"
    )


def _tree(tmp_path, with_marker):
    root = tmp_path / "proj"
    (root / "results" / "bundle").mkdir(parents=True)
    if with_marker:
        (root / MARKER).write_text("{}")
    return root


# --- projects ------------------------------------------------------------


def test_project_holding_a_marker_lists_the_app(tmp_path):
    # Arrange
    root = _tree(tmp_path, with_marker=True)
    # Act
    entries = menu_entries([_project_app()], "alice/paper", root)
    # Assert
    assert entries == [
        OpenWithEntry("Reader", "fas fa-eye", "/apps/reader/?project=alice/paper")
    ]


def test_project_without_a_marker_lists_nothing(tmp_path):
    # Arrange
    root = _tree(tmp_path, with_marker=False)
    # Act
    entries = menu_entries([_project_app()], "alice/paper", root)
    # Assert
    assert entries == []


def test_project_with_no_storage_root_lists_nothing():
    # Arrange
    configs = [_project_app()]
    # Act
    entries = menu_entries(configs, "alice/paper", None)
    # Assert
    assert entries == []


def test_app_without_opens_is_not_offered(tmp_path):
    # Arrange
    root = _tree(tmp_path, with_marker=True)
    # Act
    entries = menu_entries([_config("plain", None)], "alice/paper", root)
    # Assert
    assert entries == []


def test_entries_follow_manifest_order_then_label(tmp_path):
    # Arrange
    root = _tree(tmp_path, with_marker=True)
    opens = {"projects_with": [MARKER]}
    configs = [
        _config("zeta", opens, "Zeta", order=10),
        _config("beta", opens, "Beta", order=50),
        _config("alpha", opens, "Alpha", order=50),
    ]
    # Act
    labels = [e.label for e in menu_entries(configs, "alice/paper", root)]
    # Assert
    assert labels == ["Zeta", "Alpha", "Beta"]


# --- files ---------------------------------------------------------------


def test_file_with_a_declared_extension_lists_the_app_with_its_path():
    # Arrange
    configs = [_file_app()]
    # Act
    entries = menu_entries(configs, "alice/paper", None, "docs/My Paper.PDF")
    # Assert
    assert [e.url for e in entries] == [
        "/apps/pdfview/?project=alice/paper&file=docs/My+Paper.PDF"
    ]


def test_file_with_another_extension_lists_nothing():
    # Arrange
    configs = [_file_app()]
    # Act
    entries = menu_entries(configs, "alice/paper", None, "docs/notes.md")
    # Assert
    assert entries == []


def test_file_page_does_not_list_project_marker_apps(tmp_path):
    # Arrange
    root = _tree(tmp_path, with_marker=True)
    # Act
    entries = menu_entries([_project_app()], "alice/paper", root, "paper.pdf")
    # Assert
    assert entries == []


# --- malformed manifests -------------------------------------------------


def test_malformed_opens_is_skipped_and_the_rest_still_listed(tmp_path):
    # Arrange
    root = _tree(tmp_path, with_marker=True)
    broken = _config("broken", {"projects_with": ["../escape.json"]}, "Broken")
    # Act
    entries = menu_entries([broken, _project_app()], "alice/paper", root)
    # Assert
    assert [e.label for e in entries] == ["Reader"]


def test_malformed_opens_is_logged(tmp_path, caplog):
    # Arrange
    root = _tree(tmp_path, with_marker=True)
    broken = _config("broken", {"unknown_key": True}, "Broken")
    caplog.set_level(logging.ERROR, logger="apps.workspace.apps_app.services.open_with")
    # Act
    menu_entries([broken], "alice/paper", root)
    # Assert
    assert "broken has a malformed manifest 'opens'" in caplog.text


# --- templates -----------------------------------------------------------


def _render_partial(entries):
    return render_to_string(
        "project_app/partials/open_with_menu.html", {"open_with_entries": entries}
    )


def test_menu_renders_a_labelled_dropdown_with_each_entry():
    # Arrange
    entries = [OpenWithEntry("Reader", "fas fa-eye", "/apps/reader/?project=a/b")]
    # Act
    html = _render_partial(entries)
    # Assert
    assert (
        '<ul class="open-with-list" aria-label="Open with">' in html
        and 'href="/apps/reader/?project=a/b"' in html
        and "<span>Reader</span>" in html
    )


def test_menu_renders_nothing_without_entries():
    # Arrange
    entries = []
    # Act
    html = _render_partial(entries)
    # Assert
    assert html.strip() == ""


# --- viewer access -------------------------------------------------------


class OpenWithViewerAccessTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="ow-owner", password=PASSWORD)
        cls.stranger = User.objects.create_user(
            username="ow-stranger", password=PASSWORD
        )
        cls.project = Project.objects.create(
            slug="ow-paper", owner=cls.owner, name="ow-paper", visibility="public"
        )

    def test_owner_is_offered_the_file_app(self):
        # Arrange
        configs = [_file_app()]
        # Act
        entries = open_with_entries(self.project, self.owner, "paper.pdf", configs)
        # Assert
        assert [e.url for e in entries] == [
            "/apps/pdfview/?project=ow-owner/ow-paper&file=paper.pdf"
        ]

    def test_viewer_without_project_access_is_offered_nothing(self):
        # Arrange
        configs = [_file_app()]
        # Act
        entries = open_with_entries(self.project, self.stranger, "paper.pdf", configs)
        # Assert
        assert entries == []

    def test_unsafe_file_path_is_offered_nothing(self):
        # Arrange
        configs = [_file_app()]
        # Act
        entries = open_with_entries(self.project, self.owner, "../x/paper.pdf", configs)
        # Assert
        assert entries == []

    def test_tag_renders_no_menu_for_an_anonymous_visitor(self):
        # Arrange
        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        template = Template("{% load open_with_tags %}{% open_with_menu project %}")
        # Act
        html = template.render(Context({"request": request, "project": self.project}))
        # Assert
        assert html.strip() == ""
