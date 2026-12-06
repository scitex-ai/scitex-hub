"""JupyterLab gateway: the only server on the notebook site (design 6.2-6.3).

A pure ASGI app, run in its own process (``config/asgi_jupyter.py``). It has
no hub URLs, no hub session or auth middleware, and serves only:

* ``POST /_scitex/handoff``: redeems the hub's single-use token and sets a
  host-only ``__Host-nb`` cookie bound to (session, user);
* everything else: HTTP and WebSocket relayed to that session's JupyterLab
  over its Unix socket, with the session token.

Every request re-checks the session (active, isolated, for this host, of
this user, who is still a member). Unsafe methods and every WebSocket also
need ``Origin`` to equal this session's own origin. The browser's Cookie and
Authorization never go upstream, and Jupyter's Set-Cookie never comes back.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

import httpx
from asgiref.sync import sync_to_async

from ._isolated import require_notebook_domain
from ._isolation import JupyterNotIsolated
from ._origin import (
    COOKIE_NAME,
    LANDINGS,
    OriginRefused,
    check_session,
    hub_origin,
    label_from_host,
    mint_cookie,
    read_cookie,
    redeem_handoff,
)
from ._safe_socket import UnsafeSocket, session_socket_path
from ._settings import _raw

logger = logging.getLogger(__name__)

MAX_FORM_BYTES = 8 * 1024
MAX_BODY_BYTES = 64 * 1024 * 1024
# Review L3/N2: a real JupyterLab first load measured through this gateway on
# the dev node (Chromium, 2026-12-04): 75 requests, peak 38 in flight. 128
# leaves > 3x for extensions and a few tabs of one session loading at once.
MAX_CONCURRENT_PER_SESSION = 128
SLOT_WAIT_SECONDS = 30.0  # then 503, never an immediate refusal (review N2)
MAX_WS_MESSAGE = 64 * 1024 * 1024
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
# Upstream headers never relayed: hop-by-hop, Jupyter's cookies, and every
# header the gateway sets itself (so exactly one, ours, reaches the browser).
HOP_BY_HOP = {
    b"connection", b"keep-alive", b"proxy-authenticate", b"proxy-authorization",
    b"te", b"trailers", b"transfer-encoding", b"upgrade", b"set-cookie",
    b"content-length", b"content-security-policy", b"cross-origin-opener-policy",
    b"referrer-policy", b"x-content-type-options", b"x-frame-options",
}  # fmt: skip
DROP_REQUEST = {"host", "cookie", "authorization", "origin", "referer", "connection",
                "upgrade", "content-length", "transfer-encoding"}  # fmt: skip
SECURITY_HEADERS = [
    (b"content-security-policy", b"frame-ancestors 'none'"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-content-type-options", b"nosniff"),
]


def _scheme() -> str:
    return "http" if _raw("NB_SCHEME") == "http" else "https"


def _headers(scope) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in scope.get("headers", []):
        out[key.decode("latin-1").lower()] = value.decode("latin-1")
    return out


def _cookie(headers: dict[str, str]) -> str | None:
    try:
        jar = SimpleCookie(headers.get("cookie", ""))
    except CookieError:
        return None
    morsel = jar.get(COOKIE_NAME)
    return morsel.value if morsel else None


def _ws_recheck_seconds() -> float:
    """How often an open WebSocket re-checks its session (review M2)."""
    try:
        return max(0.2, float(_raw("WS_RECHECK") or "10"))
    except ValueError:
        return 10.0


def _env_number(name: str, default: float) -> float:
    try:
        return max(0.0, float(_raw(name) or default))
    except ValueError:
        return default


class _Busy(Exception):
    """No request slot for this session within the wait (answered 503)."""


class _SessionSlots:
    def __init__(self, limit: int):
        self.sem = asyncio.Semaphore(limit)
        self.users = 0


# Per-session in-flight cap (review L3). Requests over the cap WAIT for a slot
# (review N2): JupyterLab's first load fans out dozens of requests at once
# behind an HTTP/2 front end, and must not be refused. Entries are dropped as
# soon as no request of the session is in flight (review N6).
_session_slots: dict[str, _SessionSlots] = {}


@contextlib.asynccontextmanager
async def _session_slot(sid: str):
    limit = int(_env_number("GW_MAX_INFLIGHT", MAX_CONCURRENT_PER_SESSION)) or 1
    slot = _session_slots.get(sid)
    if slot is None:
        slot = _session_slots[sid] = _SessionSlots(limit)
    slot.users += 1
    try:
        try:
            await asyncio.wait_for(
                slot.sem.acquire(), _env_number("GW_SLOT_WAIT", SLOT_WAIT_SECONDS)
            )
        except asyncio.TimeoutError:
            raise _Busy() from None
        try:
            yield
        finally:
            slot.sem.release()
    finally:
        slot.users -= 1
        if slot.users == 0 and _session_slots.get(sid) is slot:
            del _session_slots[sid]


class _TooLarge(Exception):
    pass


def _safe_location(value: bytes) -> bool:
    """Only same-origin relative redirects; never //host or /\\host (review L2)."""
    return value.startswith(b"/") and not value.startswith((b"//", b"/\\"))


def _cookie_max_age() -> int:
    try:
        return int(_raw("TIME") or "60") * 60 + 300
    except ValueError:
        return 3900


@sync_to_async
def _load_and_check(sid: str, uid: int, label: str, gen: int | None = None):
    from apps.workspace.console_app.models import ProjectService

    service = (
        ProjectService.objects.select_related("project", "user")
        .filter(service_id=sid)
        .first()
    )
    return check_session(service, uid, label, gen)


@sync_to_async
def _redeem(token: str, label: str) -> dict:
    return redeem_handoff(token, label)


async def _plain(send, status: int, text: str, extra=()) -> None:
    body = text.encode()
    headers = [(b"content-type", b"text/plain; charset=utf-8"), (b"cache-control", b"no-store"),
               *SECURITY_HEADERS, *extra]  # fmt: skip
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


async def _read_body(receive, cap: int) -> bytes | None:
    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if len(body) > cap:
            return None
        if not message.get("more_body"):
            return body


class JupyterGateway:
    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        headers = _headers(scope)
        try:
            nb_domain = require_notebook_domain()
            host = headers.get("host", "").split(":", 1)[0].lower()
            label = label_from_host(host, nb_domain)
        except (JupyterNotIsolated, OriginRefused):
            if scope["type"] == "http":
                await _plain(send, 404, "Not found")
            else:
                await send({"type": "websocket.close", "code": 4404})
            return
        origin = f"{_scheme()}://{host}"
        if scope["type"] == "http":
            await self.http(scope, receive, send, headers, label, origin)
        elif scope["type"] == "websocket":
            await self.websocket(scope, receive, send, headers, label, origin)

    # -- HTTP -------------------------------------------------------------------

    async def http(self, scope, receive, send, headers, label, origin):
        method = scope["method"].upper()
        if scope["path"] == "/_scitex/handoff":
            # The hand-off POST comes from the hub's page, so it must carry
            # exactly the configured hub origin, and nothing else (review L1).
            try:
                allowed = hub_origin()
            except OriginRefused:
                allowed = None
            if allowed is None or headers.get("origin") != allowed:
                await _plain(
                    send, 403, "Forbidden: the hand-off must come from the hub"
                )
                return
            await self.handoff(scope, receive, send, label, method)
            return
        if method in UNSAFE and headers.get("origin") != origin:
            await _plain(send, 403, "Forbidden: cross-origin request")
            return
        try:
            data = read_cookie(_cookie(headers) or "", label, _cookie_max_age())
            target = await _load_and_check(
                data["sid"], data["uid"], label, data.get("gen", 0)
            )
        except OriginRefused:
            await _plain(
                send,
                403,
                "Forbidden: open JupyterLab from your project page on the hub",
            )
            return
        try:
            async with _session_slot(target.service_id):
                await self._relay(scope, receive, send, headers, method, target)
        except _Busy:
            await _plain(
                send,
                503,
                "JupyterLab is busy; try again",
                extra=[(b"retry-after", b"5")],
            )

    async def _relay(self, scope, receive, send, headers, method, target):
        async def body_stream():
            # Stream the request body upstream instead of buffering it (review L3).
            total = 0
            while True:
                message = await receive()
                chunk = message.get("body", b"")
                total += len(chunk)
                if total > MAX_BODY_BYTES:
                    raise _TooLarge()
                if chunk:
                    yield chunk
                if not message.get("more_body"):
                    return

        upstream_headers = {k: v for k, v in headers.items() if k not in DROP_REQUEST}
        upstream_headers["authorization"] = f"token {target.token}"
        path = scope.get("raw_path") or scope["path"].encode()
        url = "http://localhost" + path.decode("latin-1")
        if scope.get("query_string"):
            url += "?" + scope["query_string"].decode("latin-1")
        started = False
        try:
            # Connect only to the session's own socket (review H1).
            with session_socket_path(target.socket_path, target.uid) as uds:
                transport = httpx.AsyncHTTPTransport(uds=uds)
                async with httpx.AsyncClient(
                    transport=transport, timeout=60.0
                ) as client:
                    async with client.stream(method, url, headers=upstream_headers,
                                             content=body_stream()) as resp:  # fmt: skip
                        out = [
                            (k.lower(), v)
                            for k, v in resp.headers.raw
                            if k.lower() not in HOP_BY_HOP
                        ]
                        out = [
                            (k, v)
                            for k, v in out
                            if k != b"location" or _safe_location(v)
                        ]
                        await send({"type": "http.response.start", "status": resp.status_code,
                                    "headers": out + SECURITY_HEADERS})  # fmt: skip
                        started = True
                        async for chunk in resp.aiter_raw():
                            await send(
                                {
                                    "type": "http.response.body",
                                    "body": chunk,
                                    "more_body": True,
                                }
                            )
                        await send({"type": "http.response.body", "body": b""})
        except UnsafeSocket as exc:
            logger.warning(
                "JupyterLab %s: refused an unsafe upstream socket: %s",
                target.service_id,
                exc,
            )
            if not started:
                await _plain(
                    send, 403, "Forbidden: the session socket is not the session's own"
                )
        except _TooLarge:
            if not started:
                await _plain(send, 413, "Request too large")
        except httpx.HTTPError as exc:
            logger.warning("JupyterLab %s upstream error: %s", target.service_id, exc)
            if not started:
                await _plain(send, 502, "JupyterLab is not answering")

    async def handoff(self, scope, receive, send, label, method):
        if method != "POST":
            await _plain(send, 405, "Method not allowed")
            return
        body = await _read_body(receive, MAX_FORM_BYTES)
        token = (parse_qs((body or b"").decode("latin-1")).get("token") or [""])[0]
        try:
            payload = await _redeem(token, label)
            target = await _load_and_check(payload["sid"], payload["uid"], label)
        except OriginRefused as exc:
            await _plain(send, 403, f"Forbidden: {exc}")
            return
        value, max_age = mint_cookie(payload, _cookie_max_age(), target.gen)
        cookie = (f"{COOKIE_NAME}={value}; Path=/; Max-Age={max_age}; HttpOnly; Secure; "
                  "SameSite=Lax").encode()  # fmt: skip
        landing = LANDINGS.get(payload.get("landing", "lab"), "/lab").encode()
        await _plain(
            send, 303, "", extra=[(b"location", landing), (b"set-cookie", cookie)]
        )

    # -- WebSocket ------------------------------------------------------------------

    async def websocket(self, scope, receive, send, headers, label, origin):
        from websockets.asyncio.client import unix_connect

        await receive()  # websocket.connect
        if headers.get("origin") != origin:
            await send({"type": "websocket.close", "code": 4403})
            return
        try:
            data = read_cookie(_cookie(headers) or "", label, _cookie_max_age())
            target = await _load_and_check(
                data["sid"], data["uid"], label, data.get("gen", 0)
            )
        except OriginRefused:
            await send({"type": "websocket.close", "code": 4403})
            return
        path = (scope.get("raw_path") or scope["path"].encode()).decode("latin-1")
        if scope.get("query_string"):
            path += "?" + scope["query_string"].decode("latin-1")
        subprotocols = scope.get("subprotocols") or None
        try:
            # Connect only to the session's own socket (review H1).
            with session_socket_path(target.socket_path, target.uid) as uds:
                upstream = await unix_connect(
                    uds,
                    uri="ws://localhost" + path,
                    additional_headers={"Authorization": f"token {target.token}"},
                    subprotocols=subprotocols,
                    max_size=MAX_WS_MESSAGE,
                )
        except UnsafeSocket as exc:
            logger.warning(
                "JupyterLab %s: refused an unsafe upstream socket: %s",
                target.service_id,
                exc,
            )
            await send({"type": "websocket.close", "code": 4403})
            return
        except Exception as exc:  # upstream refused or gone
            logger.warning(
                "JupyterLab %s websocket upstream failed: %s", target.service_id, exc
            )
            await send({"type": "websocket.close", "code": 1011})
            return
        await send({"type": "websocket.accept", "subprotocol": upstream.subprotocol})

        async def client_to_upstream():
            while True:
                message = await receive()
                if message["type"] == "websocket.disconnect":
                    await upstream.close()
                    return
                payload = (
                    message.get("bytes")
                    if message.get("bytes") is not None
                    else message.get("text")
                )
                if payload is not None:
                    await upstream.send(payload)

        async def upstream_to_client():
            async for payload in upstream:
                key = "bytes" if isinstance(payload, bytes) else "text"
                await send({"type": "websocket.send", key: payload})
            await send({"type": "websocket.close", "code": 1000})

        async def recheck():
            # Authorization is re-checked while the socket is open (review M2):
            # revocation, logout, deactivation or stop close it with 4403.
            while True:
                await asyncio.sleep(_ws_recheck_seconds())
                try:
                    await _load_and_check(
                        data["sid"], data["uid"], label, data.get("gen", 0)
                    )
                except OriginRefused:
                    await send({"type": "websocket.close", "code": 4403})
                    return

        tasks = [asyncio.ensure_future(client_to_upstream()), asyncio.ensure_future(upstream_to_client()),
                 asyncio.ensure_future(recheck())]  # fmt: skip
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await upstream.close()


application = JupyterGateway()
