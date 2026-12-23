"""Installing a package puts no app in front of users: the Hub offers it first.

``config/settings/_offered_apps.py`` holds the decision. The made-up app here is
a real installed distribution (metadata and a Django app package on
``sys.path``), found by the same entry-point discovery as every other app.
"""

from __future__ import annotations

import importlib
import logging
import os
import sys

import pytest

pytest.importorskip(
    "scitex_sdk.app.plugins", reason="released scitex-sdk has no plugin API"
)

from django.conf import settings
from scitex_sdk.app.plugins import discover_plugin_apps

from apps.infra.workspace_app.registry import get_all_modules
from apps.workspace.docs_app._app_docs import register_installed_app_docs
from config.settings._offered_apps import (
    OFFERED_APPS,
    OFFERED_APPS_VARIABLE,
    log_held_back_apps,
    offered_plugin_apps,
)
from config.settings._optional_apps import optional_upstream_apps, with_plugin_apps

MADE_UP_CONFIG = "made_up_app._django.apps.MadeUpConfig"

#: The apps offered on 2026-12-23, before the Hub decided by name.
OFFERED_BEFORE = {
    "agents",
    "cards",
    "clew",
    "dataset",
    "figrecipe",
    "live-paper",
    "scholar",
    "seri",
    "stats",
    "storage",
    "writer",
}


@pytest.fixture
def no_added_apps():
    """This deployment adds no app of its own; the variable is put back after."""
    before = os.environ.pop(OFFERED_APPS_VARIABLE, None)
    yield
    os.environ.pop(OFFERED_APPS_VARIABLE, None)
    if before is not None:
        os.environ[OFFERED_APPS_VARIABLE] = before


@pytest.fixture
def made_up_app(tmp_path, no_added_apps):
    """An installed distribution that registers the app ``made-up``."""
    info = tmp_path / "made_up_app-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: made-up-app\nVersion: 1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[scitex.apps]\nmade-up = made_up_app._django.apps:MadeUpConfig\n"
    )
    package = tmp_path / "made_up_app" / "_django"
    package.mkdir(parents=True)
    (package.parent / "__init__.py").write_text("")
    (package / "__init__.py").write_text("")
    (package / "apps.py").write_text(
        "from django.apps import AppConfig\n\n\n"
        "class MadeUpConfig(AppConfig):\n"
        '    name = "made_up_app._django"\n'
        '    label = "made_up_app"\n'
    )
    sys.path.insert(0, str(tmp_path))
    importlib.invalidate_caches()
    yield
    sys.path.remove(str(tmp_path))
    for name in [m for m in sys.modules if m.split(".")[0] == "made_up_app"]:
        del sys.modules[name]


def test_an_app_the_hub_does_not_offer_is_not_added_to_django(made_up_app):
    # Arrange
    entries = ["scitex_ui"]
    # Act
    merged = with_plugin_apps(entries)
    # Assert
    assert MADE_UP_CONFIG not in merged


def test_an_app_this_deployment_offers_is_added_to_django(made_up_app):
    # Arrange
    os.environ[OFFERED_APPS_VARIABLE] = "other, made-up"
    # Act
    merged = with_plugin_apps(["scitex_ui"])
    # Assert
    assert MADE_UP_CONFIG in merged


def test_an_app_the_hub_does_not_offer_gets_no_docs_page(made_up_app):
    # Arrange
    pages, by_slug = [], {}
    # Act
    register_installed_app_docs(pages, by_slug, modules=[])
    # Assert
    assert "app-made-up" not in by_slug


def test_the_log_names_the_held_back_app_and_where_to_offer_it(made_up_app, caplog):
    # Arrange
    caplog.set_level(logging.WARNING, logger="config.settings._offered_apps")
    # Act
    with_plugin_apps(["scitex_ui"])
    # Assert
    assert all(
        part in caplog.text
        for part in (
            "made-up (made-up-app)",
            "config/settings/_offered_apps.py",
            OFFERED_APPS_VARIABLE,
        )
    )


def test_nothing_is_logged_when_every_installed_app_is_offered(caplog):
    # Arrange
    caplog.set_level(logging.WARNING, logger="config.settings._offered_apps")
    offered = offered_plugin_apps(discover_plugin_apps())
    # Act
    log_held_back_apps(offered)
    # Assert
    assert caplog.text == ""


def test_django_gets_the_same_apps_in_the_same_order_as_before(no_added_apps):
    # Arrange
    entries = optional_upstream_apps()
    before = [p for p in discover_plugin_apps() if p.name in OFFERED_BEFORE]
    # Act
    merged = with_plugin_apps(entries)
    # Assert
    assert merged == with_plugin_apps(entries, before)


def test_every_app_offered_before_is_still_added_to_django():
    # Arrange
    before = [p for p in discover_plugin_apps() if p.name in OFFERED_BEFORE]
    # Act
    missing = [p.name for p in before if p.app_config not in settings.INSTALLED_APPS]
    # Assert
    assert missing == []


def test_every_app_offered_before_is_offered_on_every_deployment():
    # Arrange
    offered = set(OFFERED_APPS)
    # Act
    dropped = OFFERED_BEFORE - offered
    # Assert
    assert dropped == set()


def test_no_tile_comes_from_a_package_whose_app_is_not_offered():
    # Arrange
    installed = discover_plugin_apps()
    offered = {p.distribution for p in offered_plugin_apps(installed)}
    held_back = {p.distribution for p in installed} - offered
    # Act
    listed = {module.pip_package for module in get_all_modules()}
    # Assert
    assert listed & held_back == set()


# EOF
