#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Middleware for resolving non-session authentication into ``request.user``.

This module hosts the JWT-bearer → request.user shim that lets plain Django
views (``@require_http_methods`` etc.) accept SimpleJWT access tokens
without each view having to convert to DRF (``@api_view +
IsAuthenticated``). The motivating use case is the agent-programmatic
publish flow (operator-12880): every project-scoped operation lives behind
endpoints in ``apps/infra/project_app/views/repository/api/`` that check
``request.user.is_authenticated`` — and ``request.user`` is normally
populated by Django's ``AuthenticationMiddleware`` from a session cookie.
A CLI client holding only a Bearer JWT would be silently anonymous on
those endpoints. This middleware closes that gap.

Trust model: the same one already used by the workspace console's
``terminal_broker/shell.py:_make_short_lived_jwt`` —
``RefreshToken.for_user(user).access_token`` mints a JWT that
authenticates AS the user. SimpleJWT's ``JWTAuthentication`` validates
that token's signature, expiry, and user_id claim against the database;
nothing here weakens those checks.

Pattern follows ``apps.infra.project_app.middleware.OnSiteAuthMiddleware``:
hybrid sync/async, mutates ``request.user`` only when the existing
authentication slot is empty, sets ``request._dont_enforce_csrf_checks``
when (and only when) the JWT successfully resolves — Bearer authentication
is the trust signal, mirroring the existing OnSite carve-out.
"""

from __future__ import annotations

import logging

from asgiref.sync import iscoroutinefunction, markcoroutinefunction, sync_to_async

logger = logging.getLogger(__name__)


class JWTBearerToSessionMiddleware:
    """Resolve ``Authorization: Bearer <jwt>`` → ``request.user``.

    Runs only when the upstream ``AuthenticationMiddleware`` left
    ``request.user`` anonymous AND the request carries a ``Bearer`` header.
    Browser flows (cookie sessions) are unaffected — the middleware
    short-circuits on the ``is_authenticated`` check before touching the
    Authorization header.

    Fail-closed semantics: a malformed / forged token, or a Bearer value of
    another scheme (Gitea tokens on A2A, comms participant keys, ...), leaves
    the request anonymous so the view's own authentication decides.

    An access token this Hub signed that can no longer be used (expired, or
    its user gone or inactive) is answered here with a 401 JSON body and
    ``WWW-Authenticate: Bearer error="invalid_token"`` (RFC 6750). Leaving it
    anonymous made a plain Django view answer a POST with Django's CSRF 403
    page and a GET with a login redirect, so an API client could not tell
    "refresh your token" from a final refusal (TSUBAME P5 Hub demo,
    2026-12-12). The token endpoints themselves are exempt, so a client that
    still sends its stale access token while refreshing is not locked out.

    Only narrow SimpleJWT / DRF auth exceptions are handled; any other
    exception propagates per the project's crash-loud doctrine.
    """

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        if iscoroutinefunction(get_response):
            markcoroutinefunction(self)

    def __call__(self, request):
        if iscoroutinefunction(self.get_response):
            return self._acall(request)
        refusal = self._sync_body(request)
        if refusal is not None:
            return refusal
        return self.get_response(request)

    async def _acall(self, request):
        refusal = await sync_to_async(self._sync_body, thread_sensitive=True)(request)
        if refusal is not None:
            return refusal
        return await self.get_response(request)

    def _sync_body(self, request):
        # Browser session already authenticated this request — leave it
        # entirely alone (do not even inspect the Bearer header).
        if request.user.is_authenticated:
            return None

        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith("Bearer "):
            return None

        # `Bearer scitex_xxxx` is the UI-PAT shape — routed by
        # `APIKeyAuthentication` (DRF auth class), NOT JWTAuthentication.
        # Calling JWTAuthentication on it would emit a misleading
        # "rejected token" INFO log and leave the request anonymous; DRF
        # then resolves identity via APIKeyAuthentication anyway. Skip
        # the wasted decode + log noise.
        if auth_header.startswith("Bearer scitex_"):
            return None

        # Local imports keep this middleware importable even in test setups
        # that don't have DRF wired (e.g. minimal `manage.py check`).
        from rest_framework.exceptions import AuthenticationFailed
        from rest_framework_simplejwt.authentication import JWTAuthentication
        from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

        try:
            result = JWTAuthentication().authenticate(request)
        except (InvalidToken, TokenError, AuthenticationFailed) as exc:
            # Log at INFO because a bad token is a normal client error, not
            # a server bug.
            logger.info("JWTBearerToSessionMiddleware: rejected token (%s)", exc)
            reason = _unusable_own_token_reason(auth_header[len("Bearer ") :])
            if reason is None or request.path_info in _token_endpoint_paths():
                # Not a token this Hub issued (another Bearer scheme, or
                # garbage): fail closed — stay anonymous and let the view's
                # own authentication decide.
                return None
            return _invalid_token_response(reason)
        # Any other exception (e.g. DB connection error, mis-configured
        # SECRET_KEY) is a real bug and MUST propagate so the surrounding
        # request-level error handlers / crash-loud doctrine see it.
        # Intentionally not caught here.

        if result is None:
            # No token usable for auth (e.g. header wasn't actually a JWT —
            # could be a stale scitex_xxxx API key for the MCP path).
            return None

        user, validated_token = result
        request.user = user
        request._jwt_auth = validated_token
        # Bearer auth is the trust signal — mirrors OnSiteAuthMiddleware's
        # CSRF carve-out. The token's signature already proves the
        # request's intent.
        request._dont_enforce_csrf_checks = True
        return None


def _unusable_own_token_reason(raw_token: str) -> str | None:
    """Why an access token this Hub signed can no longer authenticate.

    ``None`` when the value is not such a token (bad signature, malformed, a
    refresh token, or a credential of another Bearer scheme). PyJWT checks
    the signature before the expiry, so ``ExpiredTokenError`` is raised only
    for a token signed with this Hub's key.
    """
    from rest_framework_simplejwt.exceptions import ExpiredTokenError, TokenError
    from rest_framework_simplejwt.tokens import AccessToken

    try:
        AccessToken(raw_token.strip())
    except ExpiredTokenError:
        return "The access token has expired; obtain a new one at /api/token/refresh/."
    except TokenError:
        return None
    # Signed here and unexpired, yet JWTAuthentication refused it: the user
    # it names no longer exists or is inactive.
    return "The access token no longer identifies an active account."


def _token_endpoint_paths() -> frozenset[str]:
    from django.urls import reverse

    return frozenset((reverse("token_obtain_pair"), reverse("token_refresh")))


def _invalid_token_response(reason: str):
    from django.http import JsonResponse

    response = JsonResponse({"detail": reason, "code": "token_not_valid"}, status=401)
    response["WWW-Authenticate"] = (
        f'Bearer realm="api", error="invalid_token", error_description="{reason}"'
    )
    return response


class OnboardingGateMiddleware:
    """Hold a verified-but-unpaid account on the funnel's payment step.

    Card: hub-signup-email-stripe-funnel-20260917. PR #934 review, blocker 1.

    THE DEFECT THIS CLOSES. Verification activated and logged the account in and
    deleted the only record that it was mid-signup, so nothing anywhere — not
    middleware, not a product entry check — could tell a half-finished signup
    from a finished one. The account could request ``/``, ``/<username>/`` or any
    leaf app and simply skip the payment step. "Activate after the card" was
    template copy, not a rule.

    THE RULE NOW. Every authenticated request from an account whose durable
    authority still says PAYMENT is classified by
    :mod:`apps.infra.accounts_app.funnel`. Exempt mounts pass through (the step
    itself, account settings, sign-out, legal pages, assets, infrastructure);
    everything else is refused — a redirect for a browser, a 402 JSON body for
    an API caller.

    WHAT IT DELIBERATELY DOES NOT DO. It does not gate anonymous traffic (public
    marketing pages are not this middleware's business), it never gates staff or
    superusers (an operator locked out of the product they run is an outage),
    and it does not gate accounts that have no authority row at all — every
    account created before this funnel is outside it. The requirement itself is
    computed by :func:`apps.infra.auth_app.onboarding.payment_required`, so the
    "no provider configured" case is decided once, in one place, rather than
    being re-derived here.
    """

    sync_capable = True
    async_capable = False

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return self.get_response(request)
        if user.is_staff or user.is_superuser:
            return self.get_response(request)

        # Local imports: this module is imported by settings, which is imported
        # before the app registry is ready to hand out models.
        from apps.infra.auth_app.onboarding import payment_required

        if not payment_required(user):
            return self.get_response(request)

        from .funnel import gated_response_for, request_is_gated

        if request_is_gated(request.path):
            return gated_response_for(request)
        return self.get_response(request)


# EOF
