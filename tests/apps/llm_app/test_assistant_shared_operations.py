"""The pane offers shared SciTeX operations, chosen per app page by the Hub.

Operator, 2026-12-21 (uid 3308): which SciTeX tools the agent sees, may use and
how is the SciTeX system's design, configurable per app container. Before, an
app page offered only that app's own operations: a SERI page could not search
the literature or run a statistics operation the Hub already serves.

Real pieces only: the real test plugin under a temporary distribution
(conftest ``demo_app``) admitted exactly as an installed package's, a real user,
and the pane's real tool selection.
"""

import itertools

import pytest
from django.contrib.auth.models import User
from django.test import override_settings

from apps.infra.llm_app.assistant import shared_operations
from apps.infra.llm_app.assistant.actions import ActionContext, candidate_actions

PACKAGE = "assistant-demo"
GENERATE = f"{PACKAGE}.figures.generate"
DELETE = f"{PACKAGE}.figures.delete"
FIND = f"{PACKAGE}.sources.find"
FIGURES = f"{PACKAGE}.figures.*"

pytestmark = pytest.mark.django_db
_users = itertools.count()


def _context(page: str) -> ActionContext:
    user = User.objects.create_user(f"pane-user-{next(_users)}")
    return ActionContext(request=None, user=user, page=page)


def _offered(page: str) -> dict:
    """Operation id -> action, for what the pane could offer on ``page``."""
    return {a.operation: a for a in candidate_actions(_context(page)) if a.operation}


@pytest.mark.parametrize(
    "page, offered",
    [
        ("/apps/seri/", True),  # the app the map names
        ("/apps/other/", False),  # an app it does not name, and no "*"
        ("/project/alice/eeg/", False),  # a Hub page, and no "*"
    ],
)
def test_an_app_page_sees_the_operations_its_app_is_given(demo_app, page, offered):
    # Arrange
    tools = {"seri": [GENERATE]}
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_APP_TOOLS=tools):
        found = GENERATE in _offered(page)
    # Assert
    assert found is offered


@pytest.mark.parametrize("page", ["/apps/other/", "/project/alice/eeg/"])
def test_the_star_entry_covers_every_page_whose_app_is_not_listed(demo_app, page):
    # Arrange
    tools = {"seri": [], "*": [FIGURES]}
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_APP_TOOLS=tools):
        offered = set(_offered(page))
    # Assert
    assert {GENERATE, DELETE} <= offered


def test_an_app_listed_with_nothing_gets_nothing_from_the_star_entry(demo_app):
    # Arrange
    tools = {"seri": [], "*": [FIGURES]}
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_APP_TOOLS=tools):
        offered = set(_offered("/apps/seri/"))
    # Assert
    assert not {GENERATE, DELETE} & offered


def test_an_operation_the_hub_does_not_serve_never_reaches_the_pane(demo_app):
    # Arrange: FIND matches the pattern but is not in SCITEX_API_ENABLED_OPERATIONS,
    # so neither REST nor hosted MCP serve it.
    tools = {"*": [f"{PACKAGE}.*"]}
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_APP_TOOLS=tools):
        offered = set(_offered("/apps/seri/"))
    # Assert
    assert FIND not in offered


def test_with_the_setting_empty_the_pane_offers_no_shared_operation(demo_app):
    # Arrange
    unset = {}
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_APP_TOOLS=unset):
        offered = set(_offered("/apps/seri/"))
    # Assert
    assert not {GENERATE, DELETE} & offered


def _confirmed_offer() -> dict:
    with override_settings(
        SCITEX_HUB_ASSISTANT_APP_TOOLS={"*": [FIGURES]},
        SCITEX_HUB_ASSISTANT_CONFIRM_OPERATIONS=(GENERATE,),
    ):
        return _offered("/apps/seri/")


def test_an_operation_listed_for_confirmation_waits_for_the_user(demo_app):
    # Arrange
    operation = GENERATE
    # Act
    action = _confirmed_offer()[operation]
    # Assert
    assert action.needs_confirmation


def test_a_listed_delete_stays_a_delete(demo_app):
    # Arrange
    operation = DELETE
    # Act
    action = _confirmed_offer()[operation]
    # Assert
    assert (action.destructive, action.exposing) == (True, False)


def test_without_the_confirmation_setting_compute_operations_are_confirmed():
    # Arrange
    unset = ()
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_CONFIRM_OPERATIONS=unset):
        patterns = shared_operations.confirm_patterns()
    # Assert
    assert patterns == ("compute.*",)


def test_the_page_app_s_own_operation_is_offered_once(demo_app):
    # Arrange
    tools = {"*": [GENERATE]}
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_APP_TOOLS=tools):
        actions = candidate_actions(_context(f"/apps/{PACKAGE}/"))
    # Assert
    assert [a.operation for a in actions].count(GENERATE) == 1


def _offered_with_groups(groups: dict) -> set:
    user = User.objects.create_user(f"pane-user-{next(_users)}")
    user.profile.mcp_preferences = groups
    user.profile.save(update_fields=["mcp_preferences"])
    ctx = ActionContext(request=None, user=user, page="/apps/seri/")
    with override_settings(SCITEX_HUB_ASSISTANT_APP_TOOLS={"*": [FIGURES]}):
        return {a.operation for a in candidate_actions(ctx) if a.operation}


def test_a_tool_group_the_user_switched_off_is_off_in_the_pane(demo_app):
    # Arrange: the same switch as the MCP Tools settings page.
    groups = {"ASSISTANT-DEMO": False}
    # Act
    offered = _offered_with_groups(groups)
    # Assert
    assert not {GENERATE, DELETE} & offered


def test_switching_off_another_group_leaves_the_tools_offered(demo_app):
    # Arrange
    groups = {"STATS": False, "ASSISTANT-DEMO": True}
    # Act
    offered = _offered_with_groups(groups)
    # Assert
    assert {GENERATE, DELETE} <= offered
