"""Page steps reach the browser of the user who sent them; code to run does not."""

from __future__ import annotations

import asyncio
import json

import pytest
from asgiref.sync import sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import User
from django.test import AsyncClient, Client

from apps.infra.llm_app.routing import websocket_urlpatterns

STEPS = [{"action": "click", "selector": "#save"}]
IN_MEMORY = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def layer(settings):
    settings.CHANNEL_LAYERS = IN_MEMORY


def send_steps(sender: User, receiver: User):
    """The answer to *sender*, and what *receiver*'s open page gets."""

    async def go():
        client = AsyncClient()
        await sync_to_async(client.force_login)(sender)
        page = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns), "/ws/llm/page-steps/"
        )
        page.scope["user"] = receiver
        await page.connect()
        response = await client.post(
            "/apps/llm/api/ui-action/",
            data=json.dumps({"steps": STEPS}),
            content_type="application/json",
        )
        got = None
        if not await page.receive_nothing(timeout=0.3):
            got = await page.receive_json_from()
        await page.disconnect()
        return response.json(), got

    return asyncio.run(go())


def test_the_steps_reach_the_users_page():
    # Arrange
    user = User.objects.create_user("steps-ada")
    # Act
    _, got = send_steps(user, user)
    # Assert
    assert got == {"type": "ui_action", "steps": STEPS, "delay_ms": 900}


def test_the_sender_is_told_that_the_steps_are_not_done_yet():
    # Arrange
    user = User.objects.create_user("steps-ada")
    # Act
    answer, _ = send_steps(user, user)
    # Assert
    assert "waits until the user agrees" in answer["note"]


def test_another_users_page_gets_nothing():
    # Arrange
    ada, bob = (User.objects.create_user(n) for n in ("steps-ada", "steps-bob"))
    # Act
    _, got = send_steps(ada, bob)
    # Assert
    assert got is None


def test_there_is_no_address_that_takes_code_for_the_page():
    # Arrange
    client = Client()
    client.force_login(User.objects.create_user("steps-ada"))
    # Act
    response = client.post(
        "/apps/llm/api/eval-js/",
        data=json.dumps({"code": "1"}),
        content_type="application/json",
    )
    # Assert
    assert response.status_code == 404


def test_the_tools_and_the_package_offer_no_code_for_the_page():
    # Arrange
    from fastmcp import FastMCP

    import scitex_hub
    from scitex_hub._cli.context import context
    from scitex_hub._mcp_tools.onsite import register_onsite_tools

    server = FastMCP("onsite")
    register_onsite_tools(server)
    # Act
    tools = {tool.name for tool in asyncio.run(server.list_tools())}
    # Assert
    assert (
        "onsite_ui_action" in tools,
        "onsite_eval_js" in tools,
        hasattr(scitex_hub, "eval_js"),
        hasattr(scitex_hub.CloudClient, "eval_js"),
        "eval" in context.commands,
    ) == (True, False, False, False, False)
