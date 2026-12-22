"""No route reaches a model past the destination list, the approvals and the records.

A packaged app can bring the SDK's own chat endpoint (figrecipe did, behind its
catch-all route). The Hub's whole URL list is walked, against a real local model
server configured as the deployment's default destination.
"""

import json
import re

import pytest
from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import get_resolver
from django.urls.resolvers import RoutePattern

from apps.infra.llm_app.assistant.destinations import configured_default
from apps.infra.llm_app.models import AssistantAccountRule
from tests.apps.llm_app.restricted_destination import (
    MODEL,
    HeldProvider,
    destination,
    signed_in,
    turn_records,
)
from tests.apps.llm_app.test_assistant_app_operations import _user_project
from tests.apps.llm_app.test_assistant_pane_switch_and_actions import (
    default_destination,  # noqa: F401 (fixture)
)

pytestmark = pytest.mark.django_db(transaction=True)
SDK_CHAT = ("scitex_sdk.app._chat", "scitex_app._chat")
CHAT_PATHS = ("api/chat/stream", "api/chat/sessions/", "api/chat/sessions/1/")


@pytest.fixture
def model(default_destination):  # noqa: F811
    with HeldProvider("a leaked answer") as provider:
        default_destination(provider.base, model=MODEL)
        yield provider


def _routes(patterns, before=""):
    """Every served route: its whole pattern and its view."""
    for item in patterns:
        route = before + str(item.pattern)
        if hasattr(item, "url_patterns"):
            yield from _routes(item.url_patterns, route)
        else:
            yield route, item


def _chat_urls() -> set[str]:
    """Where a packaged chat would be: under every catch-all, and by name."""
    urls = set()
    for route, item in _routes(get_resolver().url_patterns):
        if not isinstance(item.pattern, RoutePattern):
            continue
        mount, catch_all, _rest = route.partition("<path:")
        if catch_all and "<" not in mount:
            urls |= {f"/{mount}{path}" for path in CHAT_PATHS}
        elif re.search(r"chat/(stream|sessions)", route) and "<" not in route:
            urls.add(f"/{route}")
    return {u for u in urls if not u.startswith(("/apps/llm/", "/admin/", "/media/"))}


@pytest.mark.parametrize("mount", ["", "figrecipe/"])
@pytest.mark.parametrize("path", CHAT_PATHS)
def test_the_figure_editors_own_chat_is_refused(model, tmp_path, mount, path):
    # Arrange
    user, project, _root = _user_project(tmp_path, "editor-user")
    AssistantAccountRule.objects.create(user=user)
    url = f"/apps/figrecipe/{mount}{path}?project={user.username}/{project.slug}"
    # Act
    with override_settings(BASE_DIR=tmp_path):
        with destination(model.base, record_turns=True, requires_approval=True) as d:
            answer = signed_in(user).post(
                url,
                {"prompt": "secret text", "destination_id": d},
                content_type="application/json",
            )
    # Assert
    assert (answer.status_code, model.requests, turn_records().count()) == (403, [], 0)


def test_the_figure_editor_itself_still_answers(tmp_path):
    # Arrange
    user, project, _root = _user_project(tmp_path, "drawing-user")
    url = f"/apps/figrecipe/ping?project={user.username}/{project.slug}"
    # Act
    with override_settings(BASE_DIR=tmp_path):
        answer = signed_in(user).get(url)
    # Assert
    assert answer.status_code != 403


def test_no_route_of_the_hub_reaches_the_sdks_chat(model, tmp_path):
    # Arrange: every place such an endpoint can hide in the served URL list.
    user, project, _root = _user_project(tmp_path, "walking-user")
    client, reached = signed_in(user), []
    client.raise_request_exception = False
    urls = _chat_urls()
    body = {"prompt": "hello", "destination_id": configured_default().id}
    # Act
    with override_settings(BASE_DIR=tmp_path):
        for url in sorted(urls):
            answer = client.post(
                f"{url}?project={user.username}/{project.slug}",
                body,
                content_type="application/json",
            )
            if answer.status_code == 200 or answer.streaming:
                reached.append(url)
    # Assert
    assert ("/apps/figrecipe/api/chat/stream" in urls, reached) == (True, [])


def test_no_route_is_the_sdks_chat_view_itself():
    # Arrange
    routes = list(_routes(get_resolver().url_patterns))
    # Act
    direct = [
        route
        for route, item in routes
        if getattr(item.callback, "__module__", "").startswith(SDK_CHAT)
    ]
    # Assert
    assert (len(routes) > 100, direct) == (True, [])


@pytest.mark.parametrize("package", SDK_CHAT)
def test_the_packages_own_send_function_is_closed(model, package):
    # Arrange: a package mounted tomorrow would call exactly this.
    chat = pytest.importorskip(package)
    # Act
    events = list(chat.stream_chat("secret text"))
    # Assert
    assert ([e["type"] for e in events], model.requests) == (["error"], [])


def test_a_restricted_model_is_not_served_by_the_unmanaged_route(model):
    # Arrange: the same server listed as an endpoint for the person's own key.
    from apps.infra.integrations_app.models import IntegrationConnection
    from apps.infra.llm_app.models import LLMConnection

    user = User.objects.create_user("own-key-user")
    connection = IntegrationConnection.objects.create(
        user=user, service="anthropic", status="active"
    )
    connection.set_api_key("a-key-of-ones-own")
    connection.save()
    LLMConnection.objects.create(connection=connection, default_model=MODEL)
    # Act
    with destination(model.base, record_turns=True):
        with override_settings(
            SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=False,
            SCITEX_HUB_AI_CHAT_ENDPOINTS={"anthropic": model.base},
        ):
            answer = signed_in(user).get("/apps/llm/api/model/")
    # Assert
    assert json.loads(answer.content)["success"] is False


# EOF
