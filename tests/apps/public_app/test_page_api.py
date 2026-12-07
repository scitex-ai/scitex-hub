"""The header "API" control and the Web API docs page, from one SDK catalogue.

Registry <-> UI consistency: every operation a page lists is served by this
Hub (its path resolves to the SDK operation view, not the api/v1 404), and
every link it renders lands on an entry the docs page shows.
"""

from __future__ import annotations

import re

from django.test import Client, TestCase
from django.urls import Resolver404, resolve

from apps.infra.public_app.services import api_catalog
from apps.infra.workspace_app import capabilities

BASE = "http://testserver"


def _all_page_entries():
    """``(app, entry)`` for every operation listed on any public app page."""
    pairs = []
    for module in capabilities.public_modules():
        path = module.get_url()
        for entry in api_catalog.page_entries(path, BASE):
            pairs.append((module.name, entry))
    return pairs


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def _served_by_its_operation(entry: dict) -> bool:
    """The path resolves to the SDK route named after this operation's tool."""
    try:
        match = resolve(_concrete(entry["path"]))
    except Resolver404:
        return False
    names = (match.url_name or "").removeprefix("api-").split("+")
    return entry["mcp_tool"] in names


class PageApiRegistryTest(TestCase):
    def setUp(self):
        api_catalog.reset()

    def test_some_public_app_page_lists_operations(self):
        # Arrange
        pairs = _all_page_entries()
        # Act
        apps = {app for app, _entry in pairs}
        # Assert
        assert {"my_projects", "files"} <= apps

    def test_every_listed_operation_is_in_the_hub_catalogue(self):
        # Arrange
        index = {
            e["operation_id"]
            for p in api_catalog.catalog(BASE)["packages"]
            for e in p["operations"]
        }
        # Act
        missing = [
            e["operation_id"]
            for _a, e in _all_page_entries()
            if e["operation_id"] not in index
        ]
        # Assert
        assert missing == []

    def test_every_listed_path_resolves_to_a_served_operation(self):
        # Arrange
        pairs = _all_page_entries()
        # Act
        unserved = [
            e["path"] for _a, e in pairs if not _served_by_its_operation(e)
        ]
        # Assert
        assert unserved == []

    def test_every_declared_action_operation_is_served(self):
        # Arrange
        index = {
            e["operation_id"]
            for p in api_catalog.catalog(BASE)["packages"]
            for e in p["operations"]
        }
        # Act
        unserved = [
            (m.name, a["operation"])
            for m in capabilities.public_modules()
            if m.pip_package == "scitex-hub"
            for a in m.actions
            if a.get("operation") and a["operation"] not in index
        ]
        # Assert
        assert unserved == []

    def test_docs_links_name_the_owning_distribution_and_anchor(self):
        # Arrange
        pairs = _all_page_entries()
        # Act
        bad = [
            e["docs_url"]
            for _a, e in pairs
            if not e["docs_url"].endswith("#" + e["operation_id"])
            or f"package={e['distribution']}" not in e["docs_url"]
        ]
        # Assert
        assert bad == []

    def test_a_page_of_an_app_without_operations_lists_none(self):
        # Arrange
        path = "/apps/tools/"
        # Act
        entries = api_catalog.page_entries(path, BASE)
        # Assert
        assert entries == []

    def test_a_page_outside_every_app_lists_none(self):
        # Arrange
        path = "/docs/web-api/"
        # Act
        entries = api_catalog.page_entries(path, BASE)
        # Assert
        assert entries == []


class PageApiRenderTest(TestCase):
    def setUp(self):
        api_catalog.reset()
        self.client = Client()

    def test_docs_page_of_the_hub_renders_an_entry_per_hub_operation(self):
        # Arrange
        hub = api_catalog.packages_for("scitex-hub", BASE)[0]
        # Act
        html = self.client.get(
            "/docs/web-api/", {"package": "scitex-hub"}
        ).content.decode()
        # Assert
        assert all(f'id="{op["operation_id"]}"' in html for op in hub["operations"])

    def test_every_page_link_lands_on_an_entry_of_the_docs_page(self):
        # Arrange
        by_package: dict = {}
        for _a, entry in _all_page_entries():
            by_package.setdefault(entry["distribution"], set()).add(
                entry["operation_id"]
            )
        # Act
        missing = []
        for dist, ids in by_package.items():
            html = self.client.get("/docs/web-api/", {"package": dist}).content.decode()
            missing += [oid for oid in ids if f'id="{oid}"' not in html]
        # Assert
        assert missing == []

    def test_docs_page_shows_the_four_example_interfaces(self):
        # Arrange
        url = "/docs/web-api/"
        # Act
        html = self.client.get(url, {"package": "scitex-hub"}).content.decode()
        # Assert
        assert all(
            f"api-op-panel--{kind}" in html for kind in ("curl", "python", "cli", "mcp")
        )

    def test_docs_landing_indexes_every_package(self):
        # Arrange
        titles = [p["title"] for p in api_catalog.packages_for("", BASE)]
        # Act
        html = self.client.get("/docs/web-api/").content.decode()
        # Assert
        assert all(title in html for title in titles)

    def test_docs_page_of_a_package_without_web_operations_says_so(self):
        # Arrange
        url = "/docs/web-api/"
        # Act
        html = self.client.get(
            url, {"package": "scitex-agent-container"}
        ).content.decode()
        # Assert
        assert "serves no Web API operations" in html

    def test_operations_json_is_the_sdk_catalogue(self):
        # Arrange
        from scitex_sdk.app.api_catalog import CATALOG_SCHEMA

        url = "/docs/web-api/operations.json"
        # Act
        body = self.client.get(url).json()
        # Assert
        assert body["schema"] == CATALOG_SCHEMA

    def test_operations_json_narrows_to_one_package(self):
        # Arrange
        url = "/docs/web-api/operations.json"
        # Act
        body = self.client.get(url, {"package": "scitex-hub"}).json()
        # Assert
        assert {p["distribution"] for p in body["packages"]} == {"scitex-hub"}

    def test_header_api_control_appears_on_a_page_with_operations(self):
        # Arrange
        entries = api_catalog.page_entries("/apps/my-projects/", BASE)
        from django.template import Context, Template
        from django.test import RequestFactory

        request = RequestFactory().get("/apps/my-projects/")
        # Act
        html = Template("{% load page_api %}{% page_api %}").render(
            Context({"request": request})
        )
        # Assert
        assert all(e["docs_url"].replace("&", "&amp;") in html for e in entries)

    def test_header_api_control_is_absent_on_a_page_without_operations(self):
        # Arrange
        from django.template import Context, Template
        from django.test import RequestFactory

        request = RequestFactory().get("/apps/tools/")
        # Act
        html = Template("{% load page_api %}{% page_api %}").render(
            Context({"request": request})
        )
        # Assert
        assert "header-api-menu" not in html
