"""Least-authority gate for guest accounts (HTTP and WebSocket).

``GuestAccessMiddleware`` sits after every authentication source (session,
Bearer JWT, on-site) so ``request.user`` is final.

1. For ANY signed-in account it deletes that account's expired time-boxed
   memberships, so an expired session loses access on its very next request
   with no scheduler needed (one indexed query when nothing is due).

For a guest account it then:

2. asks :func:`guest_access.guest_request_decision` -- a fail-closed allowlist
   -- whether the request may proceed, and refuses it otherwise;
3. writes one audit event per request, with the response status.

Full accounts, staff and anonymous visitors are otherwise untouched.

``GuestWebsocketGuard`` closes every WebSocket a guest account opens: the
sockets serve the terminal, agents, LLM evaluation and live editing, none of
which a guest may use.
"""

from __future__ import annotations

from django.http import JsonResponse
from django.shortcuts import redirect, render

from apps.infra.project_app.services import guest_access

#: Paths not worth one audit row each (assets the page itself pulls in).
_UNAUDITED_PREFIXES = (
    "/static/",
    "/media/",
    "/favicon.ico",
    "/sw.js",
    "/manifest.json",
)


def _wants_json(request) -> bool:
    return (
        "/api/" in request.path
        or "application/json" in request.headers.get("Accept", "")
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    )


def _refusal(request):
    if _wants_json(request):
        return JsonResponse(
            {
                "error": "guest_not_allowed",
                "detail": "Guest accounts can only use the projects shared with them.",
            },
            status=403,
        )
    return render(request, "project_app/guest/denied.html", status=403)


class GuestAccessMiddleware:
    sync_capable = True
    async_capable = False

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return self.get_response(request)
        # Any account may hold time-boxed access (a full account can accept a
        # guest invite too). Deleting the expired rows before the view runs
        # makes every membership check -- including the many that read
        # ``project.collaborators`` -- correct on this request. One indexed
        # query when nothing is due.
        guest_access.expire_due_access(user)
        if not guest_access.is_guest(user):
            return self.get_response(request)

        # Templates read this to leave out what a guest cannot use (workspace
        # panes, AI chat, console jobs, feedback). It is set HERE, by the gate
        # itself, and not by a settings-registered context processor: a deploy
        # that carried the templates but not that one settings line rendered
        # the full workspace for guests (dev re-walk, 2026-12-12).
        request.is_guest_account = True

        decision = guest_access.guest_request_decision(request)
        if decision.allowed:
            response = self.get_response(request)
            action = "request"
        elif decision.redirect_home:
            response = redirect("guest_home")
            action = "request"
        elif decision.reason == "unresolved":
            # Nothing serves this path for anyone: answer what an owner gets
            # (404), not a 403 that suggests something is there.
            from django.http import Http404

            raise Http404("Not found")
        else:
            response = _refusal(request)
            action = "denied"

        if action == "denied" or not request.path.startswith(_UNAUDITED_PREFIXES):
            guest_access.audit(
                action,
                user=user,
                project=decision.project,
                request=request,
                status_code=getattr(response, "status_code", None),
                reason=decision.reason,
            )
        return response


class GuestWebsocketGuard:
    """Channels middleware: refuse every WebSocket from a guest account.

    Wraps the router INSIDE ``AuthMiddlewareStack`` so ``scope["user"]`` is set.
    """

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "websocket":
            from channels.db import database_sync_to_async

            user = scope.get("user")
            if await database_sync_to_async(guest_access.is_guest)(user):
                await database_sync_to_async(guest_access.audit)(
                    "denied_websocket",
                    user=user,
                    path=scope.get("path", "")[:500],
                )
                await receive()  # the websocket.connect event
                await send({"type": "websocket.close", "code": 4403})
                return
        return await self.inner(scope, receive, send)
