"""The Hub as API dispatcher: registry <-> UI consistency (rules API-P002..P005).

Every operation a page lists is served (its path resolves to that operation's
own SDK route) and documented (its docs page answers 200); a manifest names
only served operations; a page without operations shows no control; docs
URLs have the skills shape and old addresses redirect; the catalogue is
machine-readable and its examples use the canonical public address.
"""

from __future__ import annotations

import re
from importlib.metadata import PackageNotFoundError, distribution

from django.template import Context, Template
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import Resolver404, resolve
from scitex_sdk.app.api_catalog import entries_by_id, unserved_operations

from apps.infra.public_app.services import api_catalog
from apps.infra.workspace_app import capabilities


def _all_page_entries():
    """``(app, entry)`` for every operation listed on any public app page."""
    return [
        (module.name, entry)
        for module in capabilities.public_modules()
        for entry in api_catalog.page_entries(module.get_url())
    ]


def _served_by_its_operation(entry: dict) -> bool:
    """The path resolves to the SDK route named after this operation's tool."""
    try:
        match = resolve(re.sub(r"\{[^}]+\}", "x", entry["path"]))
    except Resolver404:
        return False
    return entry["mcp_tool"] in (match.url_name or "").removeprefix("api-").split("+")


def _installed(module) -> bool:
    try:
        distribution(module.pip_package)
    except (PackageNotFoundError, ValueError):
        return False
    return True


def _header(path):
    request = RequestFactory().get(path)
    return Template("{% load page_api %}{% page_api %}").render(
        Context({"request": request})
    )


class DispatcherRegistryTest(TestCase):
    def setUp(self):
        api_catalog.reset()

    def test_pages_of_hub_and_leaf_apps_list_operations(self):
        # Arrange
        pairs = _all_page_entries()
        # Act
        apps = {app for app, _entry in pairs}
        # Assert
        assert {"my_projects", "files", "writer"} <= apps

    def test_the_live_paper_page_lists_every_page_action_operation(self):
        # Arrange
        expected = {
            "live-paper.papers.list",
            "live-paper.papers.download",
            "live-paper.claims.list",
            "live-paper.claims.get",
            "live-paper.citations.list",
            "live-paper.comments.list",
            "live-paper.comments.get",
            "live-paper.comments.create",
        }
        # Act
        listed = {
            e["operation_id"]
            for app, e in _all_page_entries()
            if e["distribution"] == "scitex-live-paper"
        }
        # Assert
        assert expected <= listed

    def test_every_listed_path_resolves_to_its_own_operation(self):
        # Arrange
        pairs = _all_page_entries()
        # Act
        unserved = [e["path"] for _a, e in pairs if not _served_by_its_operation(e)]
        # Assert
        assert unserved == []

    def test_every_installed_app_names_only_served_operations(self):
        # Arrange
        index = entries_by_id(api_catalog.catalog())
        # Act
        unserved = {
            m.name: unserved_operations(m.actions, index)
            for m in capabilities.public_modules()
            if _installed(m) and unserved_operations(m.actions, index)
        }
        # Assert
        assert unserved == {}

    def test_every_listed_operation_links_to_its_own_docs_page(self):
        # Arrange
        pairs = _all_page_entries()
        # Act
        bad = [
            e["docs_path"]
            for _a, e in pairs
            if e["docs_path"] != f"/docs/api/{e['distribution']}/{e['operation_id']}/"
        ]
        # Assert
        assert bad == []

    def test_a_page_of_an_app_without_operations_lists_none(self):
        # Arrange
        path = "/apps/tools/"
        # Act
        entries = api_catalog.page_entries(path)
        # Assert
        assert entries == []

    def test_a_page_outside_every_app_lists_none(self):
        # Arrange
        path = "/docs/web-api/"
        # Act
        entries = api_catalog.page_entries(path)
        # Assert
        assert entries == []

    @override_settings(SITE_URL="https://canonical.example")
    def test_examples_use_the_canonical_public_address(self):
        # Arrange
        api_catalog.reset()
        # Act
        curl = api_catalog.packages()[0]["operations"][0]["examples"]["curl"]
        # Assert
        assert "https://canonical.example/api/v1/" in curl


class DispatcherPagesTest(TestCase):
    def setUp(self):
        api_catalog.reset()
        self.client = Client()

    def test_every_page_link_answers_200(self):
        # Arrange
        paths = sorted({e["docs_path"] for _a, e in _all_page_entries()})
        # Act
        failing = [p for p in paths if self.client.get(p).status_code != 200]
        # Assert
        assert failing == []

    def test_a_section_renders_an_entry_per_operation(self):
        # Arrange
        hub = api_catalog.package("scitex-hub")
        # Act
        html = self.client.get(hub["docs_path"]).content.decode()
        # Assert
        assert all(f'id="{op["operation_id"]}"' in html for op in hub["operations"])

    def test_snippets_carry_their_language(self):
        # Arrange
        path = "/docs/api/scitex-hub/hub.projects.list/"
        # Act
        html = self.client.get(path).content.decode()
        # Assert
        assert all(
            f'class="language-{lang}"' in html for lang in ("bash", "python", "json")
        )

    def test_the_index_lists_every_section(self):
        # Arrange
        titles = [p["title"] for p in api_catalog.packages()]
        # Act
        html = self.client.get("/docs/api/").content.decode()
        # Assert
        assert all(title in html for title in titles)

    def test_a_provider_without_operations_goes_to_its_skills(self):
        # Arrange
        path = "/docs/api/scitex-agent-container/"
        # Act
        response = self.client.get(path)
        # Assert
        assert response["Location"] == "/docs/skills/scitex-agent-container/"

    def test_the_old_package_address_moves_to_the_section(self):
        # Arrange
        path = "/docs/web-api/?package=scitex-hub"
        # Act
        response = self.client.get(path)
        # Assert
        assert (response.status_code, response["Location"]) == (
            301,
            "/docs/api/scitex-hub/",
        )

    def test_the_old_package_address_of_a_skills_only_package_moves_to_skills(self):
        # Arrange
        path = "/docs/web-api/?package=scitex-agent-container"
        # Act
        response = self.client.get(path)
        # Assert
        assert response["Location"] == "/docs/skills/scitex-agent-container/"

    def test_the_old_skill_address_moves_to_the_skills_shape(self):
        # Arrange
        path = "/docs/web-api/skill/?package=scitex-sdk&namespace=scitex-app&name=25_api-registration-rule"
        # Act
        response = self.client.get(path)
        # Assert
        assert response["Location"] == (
            "/docs/skills/scitex-sdk/scitex-app/25_api-registration-rule/"
        )

    def test_the_catalogue_is_served_as_json(self):
        # Arrange
        from scitex_sdk.app.api_catalog import CATALOG_SCHEMA

        # Act
        body = self.client.get("/docs/api/catalog.json").json()
        # Assert
        assert body["schema"] == CATALOG_SCHEMA

    def test_one_section_is_served_as_json(self):
        # Arrange
        path = "/docs/api/scitex-hub/catalog.json"
        # Act
        body = self.client.get(path).json()
        # Assert
        assert [p["distribution"] for p in body["packages"]] == ["scitex-hub"]

    def test_the_old_operations_json_moves_to_the_catalogue(self):
        # Arrange
        path = "/docs/web-api/operations.json"
        # Act
        response = self.client.get(path)
        # Assert
        assert response["Location"] == "/docs/api/catalog.json"

    def test_header_control_links_every_page_operation_to_its_docs_page(self):
        # Arrange
        entries = api_catalog.page_entries("/apps/my-projects/")
        # Act
        html = _header("/apps/my-projects/")
        # Assert
        assert all(f'href="{e["docs_path"]}"' in html for e in entries)

    def test_header_control_is_absent_on_a_page_without_operations(self):
        # Arrange
        path = "/apps/tools/"
        # Act
        html = _header(path)
        # Assert
        assert "header-api-menu" not in html
