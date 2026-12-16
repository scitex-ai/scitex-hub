"""Fixtures shared by the assistant-pane tests of this directory.

``environ`` sets process environment variables for one test and
``default_destination`` points the SDK's default AI destination at a local
provider; both are defined beside the tests that introduced them.
"""

from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (  # noqa: F401
    default_destination,
    environ,
)
