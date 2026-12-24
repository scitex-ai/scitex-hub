"""Fixtures shared by the assistant-pane tests of this directory.

``demo_app`` publishes the real test plugin (assistant_test_api.py) under a
temporary distribution's ``scitex.apis`` entry point and opts it in.

``environ`` sets process environment variables for one test and
``default_destination`` points the SDK's default AI destination at a local
provider; both are defined beside the tests that introduced them.
"""

import importlib
import sys

import pytest
from django.test import override_settings

from tests.apps.llm_app.scitex_way_workspace import way_pane  # noqa: F401
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (  # noqa: F401
    default_destination,
    environ,
)

PACKAGE = "assistant-demo"


@pytest.fixture(autouse=True)
def the_long_list_of_tools():
    """The AIs of these tests state no size and are given every tool: what they
    test is that list. test_small_tools_research.py switches the few whole steps
    of a small AI on, as they are by default."""
    with override_settings(SCITEX_HUB_ASSISTANT_SMALL_TOOLS=False):
        yield


@pytest.fixture
def demo_app(tmp_path):
    """Install the test plugin's distribution metadata on sys.path, then remove it."""
    site = tmp_path / "site"
    dist = site / "scitex_assistant_demo-0.1.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: scitex-assistant-demo\nVersion: 0.1\n"
    )
    (dist / "entry_points.txt").write_text(
        f"[scitex.apis]\n{PACKAGE} = tests.apps.llm_app.assistant_test_api:PLUGIN\n"
    )
    sys.path.insert(0, str(site))
    importlib.invalidate_caches()
    with override_settings(
        BASE_DIR=tmp_path,
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
        SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(),
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(PACKAGE,),
        SCITEX_API_ENABLED_OPERATIONS=(
            f"{PACKAGE}.figures.generate",
            f"{PACKAGE}.figures.delete",
        ),
    ):
        yield tmp_path
    sys.path.remove(str(site))
    importlib.invalidate_caches()
