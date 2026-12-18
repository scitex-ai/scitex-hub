"""WebSocket proxy: ``/<owner>/<slug>/jupyter/<rest>`` -> the project's JupyterLab.

Same target rules as the HTTP proxy (``_access``): owner/member only, the
project's own running service, validated gateway and port, nothing from the
request steering the target. Refusals happen BEFORE ``accept``:

* 4401 not signed in
* 4403 Origin missing, or its host not this request's host / not in
  ALLOWED_HOSTS (defence in depth: ``AllowedHostsOriginValidator`` in
  ``config/asgi.py`` already checks ALLOWED_HOSTS, but lets a missing Origin
  through and allows any allowed host, not just this one)
* 4404 not the owner/member, or no such project
* 4503 no running JupyterLab; 4502 the upstream refused the connection

Upstream: ``ws://<gateway>:<port><base_url><rest>?<query>`` with
``Authorization: token <service token>`` and, from the browser, only the
``_xsrf`` cookie and the requested subprotocols. Text and binary frames are
pumped both ways; messages over ``WS_MAX_MESSAGE_BYTES`` close with 1009.
"""

from __future__ import annotations

import asyncio
import logging
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import Http404
from django.http.request import validate_host

from ._access import (
    JupyterUnavailable,
    active_service,
    member_project_or_404,
    target_for,
    upstream_path,
)
from ._proxy_http import _XSRF_RE, XSRF_COOKIE
from ._settings import load_settings
from ._status import refresh_status

logger = logging.getLogger(__name__)

OPEN_TIMEOUT = 10
CLOSE_TOO_BIG = 1009


def _header(scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return value.decode("latin-1")
    return None


def origin_allowed(scope) -> bool:
    """Origin present, http(s), its host in ALLOWED_HOSTS and equal to Host."""
    origin = _header(scope, b"origin")
    host = _header(scope, b"host")
    if not origin or not host:
        return False
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https", "ws", "wss") or not parts.hostname:
        return False
    if not validate_host(parts.hostname, settings.ALLOWED_HOSTS):
        return False
    return parts.netloc.lower() == host.lower()


def _xsrf_cookie(scope) -> str | None:
    raw = _header(scope, b"cookie")
    if not raw:
        return None
    try:
        morsel = SimpleCookie(raw).get(XSRF_COOKIE)
    except CookieError:
        return None
    if morsel is None or not _XSRF_RE.match(morsel.value):
        return None
    return f"{XSRF_COOKIE}={morsel.value}"


def resolve_ws_target(user, username: str, slug: str, rest: str):
    """``(service, target, cfg, path)`` or raise Http404/JupyterUnavailable."""
    project = member_project_or_404(user, username, slug)
    try:
        cfg = load_settings()
    except ValidationError as exc:
        raise JupyterUnavailable(str(exc)) from exc
    service = active_service(project)
    if service is None:
        raise JupyterUnavailable("no JupyterLab for this project")
    if refresh_status(service, cfg, max_age=cfg.status_ttl) != "running":
        raise JupyterUnavailable(f"JupyterLab is {service.status}")
    target = target_for(service, cfg)
    if target.base_url != f"/{username}/{slug}/jupyter/":
        raise JupyterUnavailable("request path is not this service's base_url")
    try:
        path = upstream_path(target.base_url, rest)
    except ValueError as exc:
        raise JupyterUnavailable("bad path") from exc
    return service, target, cfg, path


class JupyterProxyConsumer(AsyncWebsocketConsumer):
    upstream = None
    pump = None
    max_message = 0

    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=4401)
            return
        if not origin_allowed(self.scope):
            await self.close(code=4403)
            return
        kwargs = self.scope["url_route"]["kwargs"]
        try:
            service, target, cfg, path = await database_sync_to_async(
                resolve_ws_target
            )(user, kwargs["username"], kwargs["slug"], kwargs.get("rest", ""))
        except Http404:
            await self.close(code=4404)
            return
        except JupyterUnavailable as exc:
            logger.info("JupyterLab WS refused: %s", exc)
            await self.close(code=4503)
            return
        self.max_message = cfg.ws_max_message_bytes
        query = self.scope.get("query_string", b"").decode("latin-1")
        uri = f"ws://{target.host}:{target.port}{path}" + (f"?{query}" if query else "")
        headers = [("Authorization", f"token {target.token}")]
        xsrf = _xsrf_cookie(self.scope)
        if xsrf:
            headers.append(("Cookie", xsrf))
        from websockets.asyncio.client import connect

        try:
            self.upstream = await connect(
                uri,
                additional_headers=headers,
                subprotocols=self.scope.get("subprotocols") or None,
                max_size=self.max_message,
                open_timeout=OPEN_TIMEOUT,
                compression=None,
                proxy=None,
            )
        except Exception as exc:  # any handshake/transport failure
            logger.warning("JupyterLab WS upstream failed for %s: %s", uri, exc)
            await self.close(code=4502)
            return
        await self.accept(subprotocol=self.upstream.subprotocol)
        self.pump = asyncio.ensure_future(self._pump_upstream())
        await database_sync_to_async(service.mark_accessed)()

    async def _pump_upstream(self):
        from websockets.exceptions import ConnectionClosed

        try:
            async for message in self.upstream:
                if isinstance(message, str):
                    await self.send(text_data=message)
                else:
                    await self.send(bytes_data=message)
        except ConnectionClosed:
            pass
        # Upstream ended (not cancelled by disconnect): close the browser side.
        if self.upstream is not None:
            await self.close()

    async def receive(self, text_data=None, bytes_data=None):
        if self.upstream is None:
            return
        message = text_data if text_data is not None else bytes_data
        if message is None:
            return
        if len(message) > self.max_message:
            await self.close(code=CLOSE_TOO_BIG)
            return
        from websockets.exceptions import ConnectionClosed

        try:
            await self.upstream.send(message)
        except ConnectionClosed:
            await self.close()

    async def disconnect(self, code):
        pump, self.pump = self.pump, None
        if pump is not None and not pump.done():
            pump.cancel()
        upstream, self.upstream = self.upstream, None
        if upstream is not None:
            await upstream.close()
