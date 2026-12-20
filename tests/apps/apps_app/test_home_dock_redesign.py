#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/apps/apps_app/test_home_dock_redesign.py
"""Home + site dock redesign (operator, 2026-09-14, card
hub-launcher-icons-settings-app-dock-20260914).

What the operator decided, and what each test below pins:
  * ONE dock on EVERY page, rendered from the base template (and injected into
    leaf-app pages that do not use it). The old dock lived only in the launcher
    template, vanished everywhere else, and its "Files" button did not open My
    Projects.
  * Icons only; Home, My Projects, Chat, App Store; Back / Forward at the ends.
  * No header "Apps" dropdown: the logo and the dock are the way Home.
  * Icons: Cards and Storage tiles use their leaf-declared icons (no hub
    wrapper manifest remains), App Store the grid,
    My/Public Projects the same folder (Public with a globe badge).
  * New Settings and Chat tiles.
  * Home pages with dots + arrows; the footer scrolls in above the dock.

Real client, real ORM, real templates; no mocks.
"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.http import HttpResponse
from django.test import RequestFactory, TestCase

from apps.workspace.apps_app.views.launcher_order import DEFAULT_LAUNCHER_ORDER

_WORKSPACE = Path(settings.BASE_DIR) / "apps" / "workspace"


def inject_dock(request, response):
    # Imported at call time so each test reports on its own (a module-level
    # import would turn every test in this file into one collection error).
    from apps.infra.workspace_app.middleware_site_dock import inject_dock as _inject

    return _inject(request, response)


def dock_items(path):
    from apps.infra.workspace_app.site_dock import dock_items as _items

    return _items(path)


def _manifest(app_dir: str) -> dict:
    return json.loads((_WORKSPACE / app_dir / "manifest.json").read_text("utf-8"))


def _launcher_css(name: str) -> str:
    css = (_WORKSPACE / "apps_app/static/apps_app/css/launcher" / name).read_text(
        "utf-8"
    )
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def _icon_ratio(css: str, selector_regex: str):
    """The badge width as a fraction of --launcher-icon-size, from its CSS rule."""
    rule = re.search(selector_regex + r"\s*\{([^}]*)\}", css)
    if not rule:
        return None
    width = re.search(
        r"(?<![-\w])width:\s*calc\(var\(--launcher-icon-size[^)]*\)\s*\*\s*([0-9.]+)\)",
        rule.group(1),
    )
    return float(width.group(1)) if width else None


def _site_css(name: str) -> str:
    css = (Path(settings.BASE_DIR) / "static/shared/css/components" / name).read_text(
        "utf-8"
    )
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def _dock_html(content: bytes) -> str:
    text = content.decode("utf-8")
    start = text.index('<nav class="site-dock ')
    return text[start : text.index("</nav>", start)]


class _AncestorClasses(HTMLParser):
    """Records, for every element carrying ``target`` class, its ancestors' classes."""

    VOID = {"img", "input", "br", "hr", "meta", "link", "source"}

    def __init__(self, target: str):
        super().__init__()
        self.target = target
        self.stack: list[str] = []
        self.found: list[list[str]] = []

    def handle_starttag(self, tag, attrs):
        classes = dict(attrs).get("class") or ""
        if self.target in classes.split():
            self.found.append(list(self.stack))
        if tag not in self.VOID:
            self.stack.append(classes)

    def handle_endtag(self, tag):
        if tag not in self.VOID and self.stack:
            self.stack.pop()


class SiteDockOnEveryPageTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="dock-user",
            password="TestPass123!",  # pragma: allowlist secret
        )

    def setUp(self):
        self.client.force_login(self.user)

    def test_base_template_renders_the_dock_on_public_projects(self):
        # Arrange
        url = "/apps/public-projects/"
        # Act
        response = self.client.get(url)
        # Assert
        assert b"data-site-dock" in response.content

    def test_base_template_renders_the_dock_on_my_projects(self):
        # Arrange
        url = "/apps/my-projects/"
        # Act
        response = self.client.get(url)
        # Assert
        assert b"data-site-dock" in response.content

    def test_a_hub_page_gets_exactly_one_dock(self):
        # Arrange — the base template renders it; the middleware must not add
        # a second copy.
        url = "/apps/public-projects/"
        # Act
        response = self.client.get(url)
        # Assert
        assert response.content.count(b"<nav class=\"site-dock ") == 1

    def test_middleware_injects_the_dock_into_a_leaf_page(self):
        # Arrange — a leaf app serves its OWN document, no hub template.
        # (CCT 2795: the scholar leaf lives at the cutover root now; the old
        # /v2/ alias is deleted. The path is just a leaf-page example.)
        request = RequestFactory().get("/apps/scholar/")
        request.user = self.user
        response = HttpResponse("<html><body><main>leaf</main></body></html>")
        # Act
        inject_dock(request, response)
        # Assert
        assert b"data-site-dock" in response.content

    def test_injected_dock_stylesheets_carry_a_cache_buster(self):
        # Arrange — an empty ?v= let iPhone Safari keep pre-fix dock CSS.
        request = RequestFactory().get("/apps/storage/")
        request.user = self.user
        response = HttpResponse("<html><body><main>leaf</main></body></html>")
        # Act
        inject_dock(request, response)
        # Assert
        assert b"site-dock-chat.css?v=\"" not in response.content

    def test_middleware_leaves_an_embedded_frame_alone(self):
        # Arrange (same leaf-page example as above, embedded as an iframe).
        request = RequestFactory().get("/apps/scholar/", HTTP_SEC_FETCH_DEST="iframe")
        request.user = self.user
        response = HttpResponse("<html><body><main>leaf</main></body></html>")
        # Act
        inject_dock(request, response)
        # Assert
        assert b"data-site-dock" not in response.content

    def test_the_dock_stays_on_public_projects(self):
        # Arrange — the reported bug: the dock disappeared on Public Projects.
        url = "/apps/public-projects/"
        # Act
        dock = _dock_html(self.client.get(url).content)
        # Assert
        assert 'data-dock-item="my_projects"' in dock

    def test_dock_projects_button_opens_my_projects(self):
        # Arrange
        url = "/apps/public-projects/"
        # Act
        dock = _dock_html(self.client.get(url).content)
        # Assert
        assert re.search(
            r'<a href="/apps/my-projects/"\s+class="site-dock-item[^"]*"\s+data-dock-item="my_projects"',
            dock,
        )

    def test_dock_has_a_grip_labelled_tap_and_drag(self):
        # Operator 2026-09-14/15: a recognisable grip; one tap toggles, drag moves.
        # The dock renders collapsed (2026-11-26), so the grip first offers "show".
        # Arrange
        dock = _dock_html(self.client.get("/apps/").content)
        # Act
        grip = re.search(r'<button[^>]*data-dock-grabber[^>]*aria-label="([^"]+)"[^>]*>\s*<i class="([^"]+)"', dock)
        # Assert
        assert (grip.group(1), "fa-grip" in grip.group(2)) == ("Tap to show dock, drag to move", True)

    def test_dock_renders_collapsed_so_it_never_covers_content(self):
        # Live Paper QA 2026-11-26: the open dock sat over the middle of every page.
        # Arrange
        url = "/apps/"
        # Act
        dock = _dock_html(self.client.get(url).content)
        nav = re.search(r'<nav class="([^"]+)"[^>]*data-site-dock', dock)
        # Assert
        assert "site-dock--minimized" in nav.group(1).split()

    def test_dock_has_no_minimize_button(self):
        # Operator 2026-09-15 04:07: the grip tap minimizes; no "_" button.
        # Arrange
        url = "/apps/"
        # Act
        dock = _dock_html(self.client.get(url).content)
        # Assert
        assert "data-dock-minimize" not in dock

    def test_dock_phone_grip_is_a_compact_block_glyph(self):
        # Operator 2026-09-15: a 4x3 app-grid glyph, not a wide tiled strip.
        # Arrange
        css = _site_css("site-dock-grip.css")
        # Act
        rule = re.search(r"\.site-dock-grabber-blocks\s*\{([^}]*)\}", css).group(1)
        # Assert
        assert re.search(r"width:\s*30px;\s*height:\s*22px", rule)

    def test_dock_reads_back_grip_apps_forward(self):
        # Operator 2026-09-14: Back far left, Forward far right, grip between.
        # Arrange
        dock = _dock_html(self.client.get("/apps/").content)
        # Act
        order = sorted(
            ("data-dock-back", "data-dock-grabber", "data-dock-apps", "data-dock-forward"),
            key=dock.index,
        )
        # Assert
        assert order == ["data-dock-back", "data-dock-grabber", "data-dock-apps", "data-dock-forward"]

    def test_dock_grip_hit_area_is_at_least_44px(self):
        # Arrange
        css = _site_css("site-dock-grip.css")
        # Act
        rule = re.search(r"\.site-dock-grabber\s*\{([^}]*)\}", css).group(1)
        sizes = [int(v) for v in re.findall(r"min-(?:width|height):\s*(\d+)px", rule)]
        # Assert
        assert len(sizes) == 2 and min(sizes) >= 44

    def test_dock_apps_carry_short_captions_under_their_icons(self):
        # Operator 2026-09-14 (iPhone Home): icon-only buttons were unreadable.
        # Arrange
        dock = _dock_html(self.client.get("/apps/").content)
        # Act
        captions = re.findall(r'<span class="site-dock-app-label"[^>]*>([^<]+)</span>', dock)
        # Assert
        assert captions == ["Home", "Projects", "Chat", "App Store"]

    def test_dock_home_button_is_the_house(self):
        # Arrange
        items = dock_items("/apps/public-projects/")
        # Act
        home = next(item for item in items if item.key == "launcher")
        # Assert
        assert (home.icon, home.url) == ("fas fa-house", "/apps/")

    def test_dock_projects_icon_is_the_my_projects_tile_icon(self):
        # Operator 2026-09-14: dock buttons show the SAME coloured app icon as
        # their Home tile, not a bare glyph.
        # Arrange
        dock = _dock_html(self.client.get("/apps/").content)
        tile = next(t for t in self.client.get("/apps/").context["tiles"] if t["name"] == "my_projects")
        # Act
        icon = re.search(
            r'data-dock-item="my_projects".*?<span class="launcher-tile-icon[^"]*" data-tile-category="([^"]+)"',
            dock,
            re.DOTALL,
        )
        # Assert
        assert icon and icon.group(1) == tile["category"]

    def test_dock_store_icon_matches_the_app_store_tile_colour(self):
        # Arrange
        tile = next(t for t in self.client.get("/apps/").context["tiles"] if t["name"] == "store")
        # Act
        store = next(item for item in dock_items("/apps/") if item.key == "store")
        # Assert
        assert store.category == tile["category"]

    def test_dock_loads_the_shared_app_icon_palette(self):
        # Arrange — the dock is on pages that never load the launcher CSS.
        response = self.client.get("/apps/my-projects/")
        # Act
        linked = b"shared/css/components/app-icon.css" in response.content
        # Assert
        assert linked

    def test_dock_width_defaults_to_the_home_panel_width(self):
        # Arrange
        css = _site_css("site-dock.css")
        # Act
        rule = re.search(r"\.site-dock\s*\{([^}]*)\}", css).group(1)
        # Assert
        assert re.search(r"(?<![-\w])width:\s*var\(--site-dock-width\)", rule)

    def test_signed_in_landing_has_one_agent_pane(self):
        page = self.client.get("/landing/")
        assert page.status_code == 200
        assert page.content.count(b"data-dock-chat-panel") == 1
        assert page.content.count(b"data-dock-chat-launcher") == 1
        embedded = self.client.get("/landing/?embed=1")
        assert b"data-dock-chat-panel" not in embedded.content

    def test_anonymous_landing_has_no_dock(self):
        # GUARD (passes on develop by design): every dock target requires
        # sign-in, so the marketing landing must never grow a dock.
        # Arrange
        self.client.logout()
        # Act
        response = self.client.get("/landing/")
        # Assert
        assert b"data-site-dock" not in response.content

    def test_signed_in_logo_goes_home_on_every_page(self):
        # The logo used to point signed-in users at /landing/ everywhere but
        # the landing page. The operator's brief: the logo is the way Home.
        # Arrange
        url = "/apps/public-projects/"
        # Act
        content = self.client.get(url).content
        # Assert
        assert re.search(rb'<a href="/apps/"\s+class="header-logo"', content)

    def test_signed_in_logo_goes_home_from_the_landing_page(self):
        # Arrange
        url = "/landing/"
        # Act
        content = self.client.get(url).content
        # Assert
        assert re.search(rb'<a href="/apps/"\s+class="header-logo"', content)

    def test_signed_out_logo_still_points_at_the_landing_page(self):
        # GUARD (passes on develop by design): signed-out visitors keep /landing/.
        # Arrange
        self.client.logout()
        # Act
        content = self.client.get("/pricing/").content
        # Assert
        assert re.search(rb'<a href="/landing/"\s+class="header-logo"', content)

    def test_header_no_longer_renders_the_apps_dropdown(self):
        # Arrange
        url = "/apps/public-projects/"
        # Act
        response = self.client.get(url)
        # Assert
        assert b'id="global-apps"' not in response.content


class ManifestIconTest(TestCase):
    @staticmethod
    def _leaf_icon(dotted: str) -> str | None:
        """The icon the installed leaf manifest declares, if installed."""
        import importlib.util

        try:
            spec = importlib.util.find_spec(dotted)
        except (ImportError, ValueError):
            return None
        if spec is None or not spec.origin:
            return None
        manifest_path = Path(spec.origin).parent / "manifest.json"
        if not manifest_path.is_file():
            return None
        try:
            return json.loads(manifest_path.read_text()).get("icon")
        except (json.JSONDecodeError, OSError):
            return None

    def _tile_icon(self, dotted: str, tile: str) -> tuple[str, str]:
        from apps.infra.workspace_app.registry import get_module

        leaf_icon = self._leaf_icon(dotted)
        if not leaf_icon:
            self.skipTest(f"{dotted} is not installed in this environment")
        module = get_module(tile)
        if module is None:
            self.skipTest(f"{tile} tile is not registered in this environment")
        self.assertTrue(module.icon_fa, f"{tile} tile renders with no icon")
        return module.icon_fa, leaf_icon

    def test_cards_tile_uses_the_leaf_icon(self):
        # Arrange — no hub wrapper manifest remains; the tile must carry
        # the icon the leaf declares, verbatim.
        # Act
        tile_icon, leaf_icon = self._tile_icon("scitex_cards._django", "scitex-cards")
        # Assert
        self.assertEqual(tile_icon, leaf_icon)

    def test_storage_tile_uses_the_leaf_icon(self):
        # Arrange — same contract as Cards.
        # Act
        tile_icon, leaf_icon = self._tile_icon("scitex_storage._django", "storage")
        # Assert
        self.assertEqual(tile_icon, leaf_icon)

    def test_app_store_icon_is_the_grid(self):
        # Arrange
        app_dir = "apps_app"
        # Act
        icon = _manifest(app_dir)["icon"]
        # Assert
        assert icon == "fas fa-table-cells-large"

    def test_my_and_public_projects_share_one_folder_icon(self):
        # Arrange
        mine, public = _manifest("my_projects_app"), _manifest("public_projects_app")
        # Act
        icons = {mine["icon"], public["icon"]}
        # Assert
        assert icons == {"fas fa-folder"}

    def test_public_projects_carries_the_globe_badge(self):
        # Arrange
        app_dir = "public_projects_app"
        # Act
        badge = _manifest(app_dir).get("icon_badge")
        # Assert
        assert badge == "fas fa-globe"

    def test_projects_tiles_differ_in_colour(self):
        # Arrange
        mine, public = _manifest("my_projects_app"), _manifest("public_projects_app")
        # Act
        categories = (mine.get("category"), public.get("category"))
        # Assert — utility = grey, social = green (launcher/grid.css)
        assert categories == ("utility", "social")


class SettingsAndChatTilesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="link-tiles-user",
            password="TestPass123!",  # pragma: allowlist secret
        )

    def setUp(self):
        self.client.force_login(self.user)

    def _tiles(self):
        return {t["name"]: t for t in self.client.get("/apps/").context["tiles"]}

    def test_settings_and_chat_are_in_the_launcher_order(self):
        # Arrange
        order = DEFAULT_LAUNCHER_ORDER
        # Act
        chat, tools, settings_ = (
            order.index("chat"),
            order.index("tools"),
            order.index("settings"),
        )
        # Assert — Chat ends Work; Settings leads System; Tools is the final group.
        assert order.index("writer") < chat < settings_ < order.index("docs") < tools

    def test_stats_keeps_its_slot_between_scholar_and_figrecipe(self):
        # Arrange
        order = DEFAULT_LAUNCHER_ORDER
        # Act
        slot = order.index("stats")
        # Assert
        assert order.index("scholar") < slot < order.index("figrecipe")

    def test_settings_tile_opens_account_settings(self):
        # Arrange
        tiles = self._tiles()
        # Act
        tile = tiles["settings"]
        # Assert
        assert (tile["launch_url"], tile["icon_fa"]) == (
            "/accounts/settings/",
            "fas fa-gear",
        )

    def test_chat_tile_opens_the_dock_chat_route(self):
        # Arrange
        dock_chat = next(item for item in dock_items("/apps/") if item.key == "chat")
        # Act
        tile = self._tiles()["chat"]
        # Assert
        assert tile["launch_url"] == dock_chat.url == "/chat/"

    def test_settings_tile_url_resolves(self):
        # Arrange
        url = self._tiles()["settings"]["launch_url"]
        # Act
        response = self.client.get(url, follow=True)
        # Assert
        assert response.status_code == 200

    def test_link_tiles_are_marked_link_only(self):
        # Arrange
        url = "/apps/"
        # Act
        response = self.client.get(url)
        # Assert — the popover drops Pin / Details for Chat and Settings (the
        # SDK "+" slot is not a tile, so it has no popover at all)
        assert response.content.count(b'data-link-only="1"') == 2

    def test_dragged_link_tile_position_persists(self):
        # Arrange — a user reorders from the grid, which has been loaded (and
        # has seeded the catalogue). Within the System group, drop App Store in
        # front of Settings (reorder stays within a group).
        self.client.get("/apps/")
        order = ["my_projects", "public_projects", "scholar", "chat", "store", "docs", "settings"]
        # Act
        self.client.post(
            "/apps/store/api/reorder/",
            data=json.dumps({"order": order}),
            content_type="application/json",
        )
        names = [t["name"] for t in self.client.get("/apps/").context["tiles"]]
        # Assert
        assert names.index("store") < names.index("docs") < names.index("settings")

    def test_a_saved_order_never_moves_an_app_into_another_group(self):
        # Arrange — a stale / hand-made order that puts Settings first.
        self.client.get("/apps/")
        order = ["settings", "my_projects", "public_projects"]
        # Act
        self.client.post(
            "/apps/store/api/reorder/",
            data=json.dumps({"order": order}),
            content_type="application/json",
        )
        names = [t["name"] for t in self.client.get("/apps/").context["tiles"]]
        # Assert — Settings stays in System, after every Work app
        assert names.index("settings") > names.index("writer")



# EOF
