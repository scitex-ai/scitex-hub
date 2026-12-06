"""The WebSocket proxy (Channels consumer) against real loopback WS servers.

The consumer is driven through the console URLRouter WITHOUT
``AllowedHostsOriginValidator`` so its own Origin check is what is tested
(defence in depth). ``upstream`` stands in for the project's JupyterLab and
echoes; ``victim`` is another WS server inside the port range that must never
be reached.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from websockets.asyncio.server import serve

from apps.workspace.console_app import routing

from .conftest import TOKEN, jupyter_settings, make_service

pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]

PATH = "/alice/eeg/jupyter/api/kernels/k1/channels"
GOOD_HEADERS = [(b"origin", b"http://testserver"), (b"host", b"testserver")]


class EchoServer:
    def __init__(self):
        self.handshakes = []

    async def handler(self, ws):
        self.handshakes.append(
            {"path": ws.request.path, "headers": dict(ws.request.headers.raw_items())}
        )
        async for message in ws:
            await ws.send(message)

    async def __aenter__(self):
        self.server = await serve(self.handler, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()


@pytest_asyncio.fixture
async def ws_upstream():
    async with EchoServer() as server:
        yield server


@pytest_asyncio.fixture
async def ws_victim():
    async with EchoServer() as server:
        yield server


@pytest.fixture
def ws_proxy(settings, ws_upstream, ws_victim, project, other_project):
    jupyter_settings(settings, [ws_upstream.port, ws_victim.port])
    make_service(project, ws_upstream.port)
    make_service(other_project, ws_victim.port)


async def _connect(user, path=PATH, headers=GOOD_HEADERS):
    communicator = WebsocketCommunicator(
        URLRouter(routing.websocket_urlpatterns), path, headers=headers
    )
    communicator.scope["user"] = user if user is not None else AnonymousUser()
    connected, _ = await communicator.connect(timeout=5)
    return communicator, connected


async def _connected(user, **kw):
    communicator, connected = await _connect(user, **kw)
    await communicator.disconnect()
    return connected


# -- who may enter --------------------------------------------------------------


async def test_anonymous_is_refused(ws_proxy):
    # Arrange
    user = None
    # Act
    connected = await _connected(user)
    # Assert
    assert connected is False


async def test_another_user_is_refused(ws_proxy, stranger):
    # Arrange
    user = stranger
    # Act
    connected = await _connected(user)
    # Assert
    assert connected is False


async def test_another_user_never_reaches_jupyter(ws_proxy, stranger, ws_upstream):
    # Arrange
    user = stranger
    # Act
    await _connected(user)
    # Assert
    assert ws_upstream.handshakes == []


async def test_member_of_one_project_is_refused_on_another(ws_proxy, member):
    # Arrange
    path = "/mallory/other/jupyter/api/kernels/k1/channels"
    # Act
    connected = await _connected(member, path=path)
    # Assert
    assert connected is False


async def test_member_of_one_project_never_reaches_either_jupyter(
    ws_proxy, member, ws_upstream, ws_victim
):
    # Arrange
    path = "/mallory/other/jupyter/api/kernels/k1/channels"
    # Act
    await _connected(member, path=path)
    # Assert
    assert ws_upstream.handshakes + ws_victim.handshakes == []


async def test_owner_is_connected(ws_proxy, owner):
    # Arrange
    user = owner
    # Act
    connected = await _connected(user)
    # Assert
    assert connected is True


async def test_member_is_refused_while_owner_only_is_on_by_default(ws_proxy, member):
    # Arrange
    user = member
    # Act
    connected = await _connected(user)
    # Assert
    assert connected is False


async def test_member_never_reaches_jupyter_while_owner_only(
    ws_proxy, member, ws_upstream
):
    # Arrange
    user = member
    # Act
    await _connected(user)
    # Assert
    assert ws_upstream.handshakes == []


async def test_member_is_connected_when_owner_only_is_off(settings, ws_proxy, member):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_OWNER_ONLY = False
    user = member
    # Act
    connected = await _connected(user)
    # Assert
    assert connected is True


# -- Origin (defence in depth) --------------------------------------------------


async def test_missing_origin_is_refused(ws_proxy, owner):
    # Arrange
    headers = [(b"host", b"testserver")]
    # Act
    connected = await _connected(owner, headers=headers)
    # Assert
    assert connected is False


async def test_foreign_origin_is_refused(ws_proxy, owner):
    # Arrange
    headers = [(b"origin", b"https://evil.example"), (b"host", b"testserver")]
    # Act
    connected = await _connected(owner, headers=headers)
    # Assert
    assert connected is False


async def test_origin_not_matching_host_is_refused(ws_proxy, settings, owner):
    # Arrange
    settings.ALLOWED_HOSTS = ["testserver", "other.test"]
    headers = [(b"origin", b"http://other.test"), (b"host", b"testserver")]
    # Act
    connected = await _connected(owner, headers=headers)
    # Assert
    assert connected is False


async def test_foreign_origin_never_reaches_jupyter(ws_proxy, owner, ws_upstream):
    # Arrange
    headers = [(b"origin", b"https://evil.example"), (b"host", b"testserver")]
    # Act
    await _connected(owner, headers=headers)
    # Assert
    assert ws_upstream.handshakes == []


# -- the target cannot be steered -----------------------------------------------


async def test_port_parameter_does_not_reach_another_port(ws_proxy, owner, ws_victim):
    # Arrange
    path = f"{PATH}?port={ws_victim.port}&host=127.0.0.1"
    # Act
    await _connected(owner, path=path)
    # Assert
    assert ws_victim.handshakes == []


async def test_port_parameter_still_reaches_the_projects_jupyter(
    ws_proxy, owner, ws_upstream, ws_victim
):
    # Arrange
    path = f"{PATH}?port={ws_victim.port}"
    # Act
    await _connected(owner, path=path)
    # Assert
    assert ws_upstream.handshakes[0]["path"] == f"{PATH}?port={ws_victim.port}"


async def test_stopped_service_is_refused(ws_proxy, owner, project):
    # Arrange
    await project.services.all().aupdate(status="stopped")
    # Act
    connected = await _connected(owner)
    # Assert
    assert connected is False


# -- what reaches Jupyter -------------------------------------------------------


async def test_jupyter_receives_the_service_token(ws_proxy, owner, ws_upstream):
    # Arrange
    user = owner
    # Act
    await _connected(user)
    # Assert
    assert ws_upstream.handshakes[0]["headers"]["Authorization"] == f"token {TOKEN}"


async def test_only_the_xsrf_cookie_reaches_jupyter(ws_proxy, owner, ws_upstream):
    # Arrange
    headers = GOOD_HEADERS + [(b"cookie", b"sessionid=hubsession; _xsrf=2|x|y|1")]
    # Act
    await _connected(owner, headers=headers)
    # Assert
    assert ws_upstream.handshakes[0]["headers"]["Cookie"] == "_xsrf=2|x|y|1"


async def test_text_frames_are_relayed_both_ways(ws_proxy, owner):
    # Arrange
    communicator, _ = await _connect(owner)
    # Act
    await communicator.send_to(text_data='{"msg": "execute"}')
    echoed = await communicator.receive_from(timeout=5)
    await communicator.disconnect()
    # Assert
    assert echoed == '{"msg": "execute"}'


async def test_binary_frames_are_relayed_both_ways(ws_proxy, owner):
    # Arrange
    communicator, _ = await _connect(owner)
    # Act
    await communicator.send_to(bytes_data=b"\x00\x01binary")
    echoed = await communicator.receive_output(timeout=5)
    await communicator.disconnect()
    # Assert
    assert echoed["bytes"] == b"\x00\x01binary"


async def test_oversized_message_closes_the_socket(ws_proxy, settings, owner):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_WS_MAX_MESSAGE_BYTES = 8
    communicator, _ = await _connect(owner)
    # Act
    await communicator.send_to(text_data="x" * 64)
    output = await communicator.receive_output(timeout=5)
    await communicator.disconnect()
    # Assert
    assert (output["type"], output.get("code")) == ("websocket.close", 1009)
