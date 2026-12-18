"""Own origin (design 6): hand-off token, session cookie, gateway relay and refusals."""

from __future__ import annotations

# The gateway's DB work runs through thread-sensitive sync_to_async. Driving it
# with async_to_sync (not asyncio.run) runs those calls on the test thread, inside
# the test's transaction, so plain django_db works and no test pays for a full
# database flush (transaction=True cost ~100 s per test in CI).
import asyncio
import os
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode

import pytest
from asgiref.sync import async_to_sync
from asgiref.testing import ApplicationCommunicator
from django.contrib.auth.models import User
from django.core import signing

from apps.infra.project_app.models import ProjectMembership
from apps.workspace.console_app.models import ProjectService
from apps.workspace.console_app.services.jupyter_lab import _origin
from apps.workspace.console_app.services.jupyter_lab._isolation import ISOLATION_MARKER
from apps.workspace.console_app.services.jupyter_lab.gateway import JupyterGateway

from .conftest import jupyter_settings
from .unix_upstream import UnixUpstream

NB = "scitex-nb-test.net"
LABEL_A = "a" * 26
LABEL_B = "b" * 26
HOST_A = f"{LABEL_A}.{NB}"
ORIGIN_A = f"https://{HOST_A}"
HUB_ORIGIN = "https://scitex.ai"
ME = os.getuid()
raw_headers: list = []


@pytest.fixture
def upstream():
    server = UnixUpstream()
    yield server
    server.stop()


@pytest.fixture
def nb(settings):
    jupyter_settings(settings, [18800, 18809])
    settings.SCITEX_HUB_JUPYTER_NB_DOMAIN = NB
    settings.SCITEX_HUB_JUPYTER_HANDOFF_KEY = "k" * 40
    settings.SCITEX_HUB_JUPYTER_HUB_ORIGIN = HUB_ORIGIN
    settings.SCITEX_HUB_JUPYTER_OWNER_ONLY = False
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    }


def _session(project, user, upstream, label=LABEL_A, status="running"):
    return ProjectService.objects.create(
        project=project, user=user, service_type="jupyter", port=18800 + (label == LABEL_B),
        status=status,
        config={"isolation": ISOLATION_MARKER, "origin_label": label, "uid": ME,
                "token": "t" * 43, "socket_path": upstream.socket_path, "mode": "rw"},
    )  # fmt: skip


def _http(method, path, host=HOST_A, headers=(), body=b""):
    raw_headers.clear()
    scope = {
        "type": "http", "method": method, "path": path, "raw_path": path.encode(),
        "query_string": b"", "headers": [(b"host", host.encode()), *headers],
    }  # fmt: skip

    async def run():
        comm = ApplicationCommunicator(JupyterGateway(), scope)
        await comm.send_input(
            {"type": "http.request", "body": body, "more_body": False}
        )
        start = await comm.receive_output(timeout=10)
        raw_headers.extend(start["headers"])
        chunks = []
        while True:
            msg = await comm.receive_output(timeout=10)
            chunks.append(msg.get("body", b""))
            if not msg.get("more_body"):
                break
        return start["status"], dict(start["headers"]), b"".join(chunks)

    return async_to_sync(run)()


def _handoff(token, origin=HUB_ORIGIN, host=HOST_A):
    form = urlencode({"token": token}).encode()
    headers = [
        (b"origin", origin.encode()),
        (b"content-type", b"application/x-www-form-urlencoded"),
    ]
    return _http("POST", "/_scitex/handoff", host=host, headers=headers, body=form)


def _cookie_header(set_cookie: bytes) -> tuple[bytes, bytes]:
    return (b"cookie", set_cookie.split(b";", 1)[0])


# -- hand-off token ------------------------------------------------------------------


@pytest.mark.django_db
def test_a_handoff_sets_a_host_only_session_cookie(nb, owner, project, upstream):
    # Arrange
    service = _session(project, owner, upstream)
    # Act
    status, headers, _ = _handoff(_origin.mint_handoff(service, owner))
    # Assert
    cookie = headers[b"set-cookie"]
    assert (
        status == 303
        and cookie.startswith(b"__Host-nb=")
        and b"domain=" not in cookie.lower()
    )


@pytest.mark.django_db
def test_a_handoff_token_works_only_once(nb, owner, project, upstream):
    # Arrange
    token = _origin.mint_handoff(_session(project, owner, upstream), owner)
    _handoff(token)
    # Act
    status, _, body = _handoff(token)
    # Assert
    assert (status, b"already used" in body) == (403, True)


@pytest.mark.django_db
def test_a_handoff_token_for_another_session_host_is_refused(
    nb, owner, project, upstream
):
    # Arrange
    token = _origin.mint_handoff(_session(project, owner, upstream), owner)
    # Act
    status, _, _ = _handoff(
        token, origin=f"https://{LABEL_B}.{NB}", host=f"{LABEL_B}.{NB}"
    )
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_an_expired_handoff_token_is_refused(nb, owner, project, upstream):
    # Arrange: a genuinely old token from a back-dated signer (no clock patching).
    service = _session(project, owner, upstream)

    class OldSigner(signing.TimestampSigner):
        def timestamp(self):
            return signing.b62_encode(int(time.time()) - 120)

    token = OldSigner(key=_origin.handoff_key(), salt=_origin.HANDOFF_SALT).sign_object(
        {
            "sid": str(service.service_id),
            "uid": owner.pk,
            "label": LABEL_A,
            "nonce": "n",
        },
        compress=True,
    )
    # Act
    status, _, body = _handoff(token)
    # Assert
    assert (status, b"expired" in body) == (403, True)


@pytest.mark.django_db
def test_a_tampered_handoff_token_is_refused(nb, owner, project, upstream):
    # Arrange
    token = _origin.mint_handoff(_session(project, owner, upstream), owner)
    # Act
    status, _, _ = _handoff(token[:-2] + ("A" if token[-2] != "A" else "B") + token[-1])
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_a_cross_origin_handoff_post_is_refused(nb, owner, project, upstream):
    # Arrange
    token = _origin.mint_handoff(_session(project, owner, upstream), owner)
    # Act
    status, _, _ = _handoff(token, origin="https://evil.example")
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_a_handoff_for_a_stopped_session_is_refused(nb, owner, project, upstream):
    # Arrange
    service = _session(project, owner, upstream)
    token = _origin.mint_handoff(service, owner)
    ProjectService.objects.filter(pk=service.pk).update(status="stopped")
    # Act
    status, _, _ = _handoff(token)
    # Assert
    assert status == 403


# -- relay -------------------------------------------------------------------------------


@pytest.fixture
def opened(nb, owner, project, upstream):
    service = _session(project, owner, upstream)
    _, headers, _ = _handoff(_origin.mint_handoff(service, owner))
    return _cookie_header(headers[b"set-cookie"])


@pytest.mark.django_db
def test_a_request_without_the_cookie_is_refused(nb, owner, project, upstream):
    # Arrange
    _session(project, owner, upstream)
    # Act
    status, _, _ = _http("GET", "/lab")
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_a_request_with_the_cookie_reaches_jupyter(opened, upstream):
    # Arrange
    # Act
    status, _, _ = _http("GET", "/api/status", headers=[opened])
    # Assert
    assert (status, upstream.requests[-1]["path"]) == (200, "/api/status")


@pytest.mark.django_db
def test_jupyter_gets_the_session_token_and_never_the_browser_cookie(opened, upstream):
    # Arrange
    hub_cookie = (b"cookie", opened[1] + b"; sessionid=HUBSESSION; csrftoken=X")
    # Act
    _http("GET", "/api/status", headers=[hub_cookie])
    # Assert
    got = {k.lower(): v for k, v in upstream.requests[-1]["headers"].items()}
    assert (got.get("authorization"), "cookie" in got) == ("token " + "t" * 43, False)


@pytest.mark.django_db
def test_jupyters_set_cookie_never_reaches_the_browser(opened, upstream):
    # Arrange
    # Act
    _, headers, _ = _http("GET", "/api/status", headers=[opened])
    # Assert
    assert b"set-cookie" not in headers


@pytest.mark.django_db
def test_responses_carry_the_isolation_headers(opened, upstream):
    # Arrange
    # Act
    _, headers, _ = _http("GET", "/api/status", headers=[opened])
    # Assert
    assert (headers[b"content-security-policy"], headers[b"cross-origin-opener-policy"]) == (
        b"frame-ancestors 'none'", b"same-origin",
    )  # fmt: skip


@pytest.mark.django_db
def test_a_cookie_for_session_a_is_refused_on_session_b(
    opened, owner, project, upstream
):
    # Arrange
    _session(project, owner, upstream, label=LABEL_B)
    # Act
    status, _, _ = _http("GET", "/api/status", host=f"{LABEL_B}.{NB}", headers=[opened])
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_an_unsafe_request_from_a_foreign_origin_is_refused(opened, upstream):
    # Arrange
    # Act
    status, _, _ = _http(
        "POST", "/api/contents", headers=[opened, (b"origin", b"https://evil.example")]
    )
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_removing_the_member_closes_the_gateway(nb, member, project, upstream):
    # Arrange
    service = _session(project, member, upstream)
    _, headers, _ = _handoff(_origin.mint_handoff(service, member))
    cookie = _cookie_header(headers[b"set-cookie"])
    ProjectMembership.objects.filter(project=project, user=member).delete()
    # Act
    status, _, _ = _http("GET", "/api/status", headers=[cookie])
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_a_host_outside_the_notebook_domain_is_not_found(nb):
    # Arrange
    # Act
    status, _, _ = _http("GET", "/lab", host="scitex.ai")
    # Assert
    assert status == 404


@pytest.mark.django_db
def test_a_websocket_from_a_foreign_origin_is_closed_before_accept(opened):
    # Arrange
    scope = {"type": "websocket", "path": "/api/kernels/x/channels", "raw_path": b"/api/kernels/x/channels",
             "query_string": b"", "subprotocols": [],
             "headers": [(b"host", HOST_A.encode()), (b"origin", b"https://evil.example"), opened]}  # fmt: skip

    async def run():
        comm = ApplicationCommunicator(JupyterGateway(), scope)
        await comm.send_input({"type": "websocket.connect"})
        return await comm.receive_output(timeout=10)

    # Act
    message = async_to_sync(run)()
    # Assert
    assert message == {"type": "websocket.close", "code": 4403}


@pytest.mark.django_db
def test_jupyters_own_csp_is_replaced_by_exactly_one_gateway_csp(opened, upstream):
    # Arrange: the real upstream sends "frame-ancestors 'self'".
    # Act
    _http("GET", "/api/status", headers=[opened])
    # Assert
    csp = [v for k, v in raw_headers if k == b"content-security-policy"]
    assert csp == [b"frame-ancestors 'none'"]


# -- review fixes (2026-12-04) ------------------------------------------------------


def _session_at(project, user, socket_path, uid, label=LABEL_A):
    return ProjectService.objects.create(
        project=project, user=user, service_type="jupyter", port=18800 + (label == LABEL_B),
        status="running",
        config={"isolation": ISOLATION_MARKER, "origin_label": label, "uid": uid,
                "token": "t" * 43, "socket_path": socket_path, "mode": "rw"},
    )  # fmt: skip


def _open(project, user, socket_path, uid):
    service = _session_at(project, user, socket_path, uid)
    _, headers, _ = _handoff(_origin.mint_handoff(service, user))
    return service, _cookie_header(headers[b"set-cookie"])


@pytest.mark.django_db
def test_h1_a_planted_symlink_at_the_session_socket_is_refused(
    nb, owner, project, upstream
):
    # Arrange: the session's run/jupyter.sock is a symlink to another socket.
    evil = UnixUpstream()
    link_dir = upstream.root / "planted"
    link_dir.mkdir()
    link = link_dir / "jupyter.sock"
    os.symlink(evil.socket_path, link)
    service = _session_at(project, owner, str(link), ME)
    # A valid cookie minted directly, so this test does not depend on the hand-off.
    value, _ = _origin.mint_cookie(
        {"sid": str(service.service_id), "uid": owner.pk, "label": LABEL_A}, 3600
    )
    cookie = (b"cookie", f"{_origin.COOKIE_NAME}={value}".encode())
    # Act
    status, _, _ = _http("GET", "/api/status", headers=[cookie])
    evil.stop()
    # Assert
    assert (status, evil.requests) == (403, [])


@pytest.mark.django_db
def test_h1_a_socket_owned_by_another_uid_is_refused(nb, owner, project, upstream):
    # Arrange
    _, cookie = _open(project, owner, upstream.socket_path, ME + 1)
    # Act
    status, _, _ = _http("GET", "/api/status", headers=[cookie])
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_l1_a_handoff_from_the_session_origin_is_refused(nb, owner, project, upstream):
    # Arrange: only the configured hub origin may submit the hand-off.
    token = _origin.mint_handoff(_session(project, owner, upstream), owner)
    # Act
    status, _, _ = _handoff(token, origin=ORIGIN_A)
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_l1_a_handoff_with_a_null_origin_is_refused(nb, owner, project, upstream):
    # Arrange
    token = _origin.mint_handoff(_session(project, owner, upstream), owner)
    # Act
    status, _, _ = _handoff(token, origin="null")
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_l1_without_a_configured_hub_origin_every_handoff_is_refused(
    settings, nb, owner, project, upstream
):
    # Arrange: without the hub origin the notebook site is disabled outright
    # (review N5), so the hand-off gets the gateway's 404, never a cookie.
    token = _origin.mint_handoff(_session(project, owner, upstream), owner)
    settings.SCITEX_HUB_JUPYTER_HUB_ORIGIN = ""
    # Act
    status, _, _ = _handoff(token)
    # Assert
    assert status == 404


@pytest.mark.django_db
def test_l2_a_protocol_relative_redirect_is_dropped(opened, upstream):
    # Arrange: upstream answers 302 Location: //evil.example/x
    # Act
    status, headers, _ = _http("GET", "/redir//evil.example/x", headers=[opened])
    # Assert
    assert (status, b"location" in headers) == (302, False)


@pytest.mark.django_db
def test_l2_a_relative_redirect_is_kept(opened, upstream):
    # Arrange
    # Act
    _, headers, _ = _http("GET", "/redir/lab/tree", headers=[opened])
    # Assert
    assert headers.get(b"location") == b"/lab/tree"


def _burst(n, path, cookie, host=HOST_A):
    """n concurrent GETs through one gateway; returns their statuses."""
    scope = {
        "type": "http", "method": "GET", "path": path, "raw_path": path.encode(),
        "query_string": b"", "headers": [(b"host", host.encode()), cookie],
    }  # fmt: skip

    async def one():
        comm = ApplicationCommunicator(JupyterGateway(), dict(scope))
        await comm.send_input({"type": "http.request", "body": b"", "more_body": False})
        start = await comm.receive_output(timeout=30)
        while (await comm.receive_output(timeout=30)).get("more_body"):
            pass
        return start["status"]

    async def run():
        return await asyncio.gather(*[one() for _ in range(n)])

    return async_to_sync(run)()


@pytest.mark.django_db
def test_n2_a_burst_like_a_first_page_load_is_served_not_refused(
    nb, owner, project, upstream
):
    # Arrange: 40 overlapping requests (5x the old cap of 8), as an HTTP/2
    # front end delivers JupyterLab's first load.
    _, cookie = _open(project, owner, upstream.socket_path, ME)
    # Act
    statuses = _burst(40, "/slow/300/static/x.js", cookie)
    # Assert
    assert statuses == [200] * 40


@pytest.mark.django_db
def test_n2_a_request_without_a_slot_in_time_gets_503_not_a_hang(
    settings, nb, owner, project, upstream
):
    # Arrange: one slot, 0.2 s wait, and the first request holds it for 1 s.
    settings.SCITEX_HUB_JUPYTER_GW_MAX_INFLIGHT = "1"
    settings.SCITEX_HUB_JUPYTER_GW_SLOT_WAIT = "0.2"
    _, cookie = _open(project, owner, upstream.socket_path, ME)
    # Act
    statuses = _burst(2, "/slow/1000/api/x", cookie)
    # Assert
    assert sorted(statuses) == [200, 503]


@pytest.mark.django_db
def test_n6_per_session_slots_are_dropped_when_idle(nb, owner, project, upstream):
    # Arrange
    from apps.workspace.console_app.services.jupyter_lab import gateway

    _, cookie = _open(project, owner, upstream.socket_path, ME)
    # Act
    _burst(3, "/slow/50/api/x", cookie)
    # Assert
    assert gateway._session_slots == {}


@pytest.mark.django_db
def test_l6_a_deactivated_user_is_refused(opened, owner, upstream):
    # Arrange
    User.objects.filter(pk=owner.pk).update(is_active=False)
    # Act
    status, _, _ = _http("GET", "/api/status", headers=[opened])
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_l6_logout_revokes_the_notebook_cookie(opened, owner, upstream):
    # Arrange
    from django.contrib.auth.signals import user_logged_out

    user_logged_out.send(sender=User, request=None, user=owner)
    # Act
    status, _, _ = _http("GET", "/api/status", headers=[opened])
    # Assert
    assert status == 403


@pytest.mark.django_db
def test_l6_logout_of_a_deleted_account_does_not_fail(owner):
    # Arrange: account deletion logs the user out after the row is gone.
    from django.contrib.auth.signals import user_logged_out

    owner.delete()
    # Act
    responses = user_logged_out.send(sender=User, request=None, user=owner)
    # Assert
    assert len(responses) >= 1


@pytest.mark.django_db
def test_m2_an_open_websocket_is_closed_when_the_session_is_revoked(
    settings, nb, owner, project
):
    # Arrange: a real WebSocket upstream on a Unix socket; recheck every 0.3 s.
    import threading

    from asgiref.sync import sync_to_async
    from websockets.asyncio.server import unix_serve

    settings.SCITEX_HUB_JUPYTER_WS_RECHECK = "0.3"
    root = Path(tempfile.mkdtemp(prefix="ws", dir="/tmp"))
    sock_path = str(root / "jupyter.sock")
    ready = threading.Event()

    async def echo(ws):
        async for message in ws:
            await ws.send(message)

    def run_server():
        async def main():
            async with unix_serve(echo, sock_path):
                ready.set()
                await asyncio.Future()

        asyncio.run(main())

    threading.Thread(target=run_server, daemon=True).start()
    ready.wait(5)
    service, cookie = _open(project, owner, sock_path, ME)
    scope = {"type": "websocket", "path": "/api/kernels/x/channels", "raw_path": b"/api/kernels/x/channels",
             "query_string": b"", "subprotocols": [],
             "headers": [(b"host", HOST_A.encode()), (b"origin", ORIGIN_A.encode()), cookie]}  # fmt: skip

    async def run():
        comm = ApplicationCommunicator(JupyterGateway(), scope)
        await comm.send_input({"type": "websocket.connect"})
        accepted = await comm.receive_output(timeout=10)
        await sync_to_async(ProjectService.objects.filter(pk=service.pk).update)(
            status="stopped"
        )
        closed = await comm.receive_output(timeout=10)
        return accepted["type"], closed

    # Act
    accepted, closed = async_to_sync(run)()
    # Assert
    assert (accepted, closed) == (
        "websocket.accept",
        {"type": "websocket.close", "code": 4403},
    )
