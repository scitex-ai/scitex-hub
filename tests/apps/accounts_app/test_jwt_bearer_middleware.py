#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end tests for ``JWTBearerToSessionMiddleware``.

The middleware lets plain Django views (``@require_http_methods``) accept a
SimpleJWT access token in the ``Authorization: Bearer …`` header without
the views themselves switching to DRF (``@api_view + IsAuthenticated``).
This file exercises that contract through the **real** middleware stack
and a **real** project-scoped endpoint
(``apps.infra.project_app.views.repository.api.git_status.api_git_status``)
— no mocks, no monkeypatch, no patched internals.

Two contracts, both required by the publish-flow design intent
(operator-12880 "ユーザは gitea を意識しないつくり") + the
review-hardening directive (catch only specific JWT errors, fail closed
on anything malformed):

1. POSITIVE — A valid JWT minted via
   ``RefreshToken.for_user(user).access_token`` reaches the project-scoped
   view AS that user; the owner-based read-access check passes and the
   view does not refuse.

2. NEGATIVE — A garbage / forged Bearer leaves the request anonymous,
   so the same view refuses in its JSON body — proof
   that the middleware cannot be tricked into authenticating an
   attacker.
"""

from __future__ import annotations

import json
from datetime import timedelta

import jwt as pyjwt
import pytest
from django.contrib.auth.models import User
from django.test import Client
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.infra.project_app.models import Project

#: What the status view answers to somebody who may not read the project.
REFUSED = b"You do not have permission to do this."


def _mint_access_token(user: User) -> str:
    """Real JWT issuance — the same call path the workspace console uses
    (``terminal_broker/shell.py:_make_short_lived_jwt``).
    """
    return str(RefreshToken.for_user(user).access_token)


@pytest.mark.django_db
def test_valid_bearer_jwt_authenticates_request_as_owner():
    """POSITIVE — valid JWT resolves to the owner; read-access granted."""
    # Arrange
    owner = User.objects.create_user(
        username="jwt-positive", email="jwt-positive@example.com", password="x"
    )
    project = Project.objects.create(
        name="jwt-positive-proj",
        slug="jwt-positive-proj",
        description="middleware positive-path probe",
        owner=owner,
        visibility="private",
    )
    token = _mint_access_token(owner)
    client = Client()

    # Act
    response = client.get(
        f"/{owner.username}/{project.slug}/api/git/status/",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    # Assert — the owner-as-resolved-by-middleware passes the read-access
    # check; the view either succeeds or fails for an unrelated reason
    # (e.g. project dir not on disk in the test setup), but it MUST NOT
    # come back with the refusal that signals the
    # middleware never resolved the user.
    assert REFUSED not in response.content


@pytest.mark.django_db
def test_garbage_bearer_leaves_request_anonymous_and_denies():
    """NEGATIVE — forged Bearer must NOT trick the middleware. Owner-scoped
    private project is denied because ``request.user`` stays anonymous."""
    # Arrange
    owner = User.objects.create_user(
        username="jwt-negative", email="jwt-negative@example.com", password="x"
    )
    project = Project.objects.create(
        name="jwt-negative-proj",
        slug="jwt-negative-proj",
        description="middleware negative-path probe",
        owner=owner,
        visibility="private",
    )
    client = Client()

    # Act
    response = client.get(
        f"/{owner.username}/{project.slug}/api/git/status/",
        HTTP_AUTHORIZATION="Bearer this.is.not-a-real-jwt",
    )

    # Assert — fail-closed: the malformed token produced an anonymous
    # request, the private owner-only project denied access, and the JSON
    # body says so verbatim.
    assert REFUSED in response.content


# --- A token this Hub signed that can no longer be used: 401, not CSRF 403 ---
#
# Found by the TSUBAME P5 Hub demo (2026-12-12): an API client POSTed to the
# DataStore with an expired access token. The middleware left the request
# anonymous, the view is not CSRF-exempt, and Django answered with its CSRF
# 403 page, which the client took as a final refusal instead of "refresh".

DATASTORE_URL = "/platform/api/data/bearer-probe/record/"


def _expired_access_token(user: User) -> str:
    token = AccessToken.for_user(user)
    token.set_exp(lifetime=-timedelta(minutes=5))
    return str(token)


@pytest.fixture
def expired_post_response(db):
    """A CSRF-enforcing client POSTs to the DataStore with an expired token."""
    user = User.objects.create_user(
        username="jwt-expired-post", email="jwt-expired-post@example.com"
    )
    return Client(enforce_csrf_checks=True).post(
        DATASTORE_URL,
        data=json.dumps({"project_id": 1, "data": {}}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {_expired_access_token(user)}",
    )


def test_expired_bearer_on_post_is_401_not_csrf_403(expired_post_response):
    # Arrange
    response = expired_post_response
    # Act
    status = response.status_code
    # Assert
    assert status == 401


def test_expired_bearer_401_body_says_token_not_valid(expired_post_response):
    # Arrange
    response = expired_post_response
    # Act
    body = response.json()
    # Assert
    assert body["code"] == "token_not_valid"


def test_expired_bearer_401_names_invalid_token_scheme(expired_post_response):
    # Arrange
    response = expired_post_response
    # Act
    challenge = response["WWW-Authenticate"]
    # Assert
    assert 'error="invalid_token"' in challenge


@pytest.mark.django_db
def test_expired_bearer_on_get_is_401_not_login_redirect():
    # Arrange
    user = User.objects.create_user(
        username="jwt-expired-get", email="jwt-expired-get@example.com"
    )
    token = _expired_access_token(user)
    # Act
    response = Client().get(DATASTORE_URL, HTTP_AUTHORIZATION=f"Bearer {token}")
    # Assert
    assert response.status_code == 401


@pytest.mark.django_db
def test_bearer_of_inactive_user_is_401():
    # Arrange
    user = User.objects.create_user(
        username="jwt-inactive", email="jwt-inactive@example.com"
    )
    token = _mint_access_token(user)
    user.is_active = False
    user.save(update_fields=["is_active"])
    # Act
    response = Client().get(DATASTORE_URL, HTTP_AUTHORIZATION=f"Bearer {token}")
    # Assert
    assert response.status_code == 401


@pytest.mark.django_db
def test_jwt_signed_with_another_key_stays_anonymous():
    """A JWT-shaped value this Hub did not sign may belong to another Bearer
    scheme; it must not be answered as an invalid Hub token."""
    # Arrange
    user = User.objects.create_user(
        username="jwt-foreign", email="jwt-foreign@example.com"
    )
    claims = dict(AccessToken.for_user(user).payload)
    foreign = pyjwt.encode(claims, "not-this-hubs-signing-key", algorithm="HS256")
    # Act
    response = Client().get(DATASTORE_URL, HTTP_AUTHORIZATION=f"Bearer {foreign}")
    # Assert: @login_required redirects the anonymous request, as before
    assert response.status_code == 302


@pytest.mark.django_db
def test_refresh_endpoint_accepts_a_stale_bearer_header():
    """A client that still sends its expired access token while refreshing
    gets its new pair, not a 401 from this middleware."""
    # Arrange
    user = User.objects.create_user(
        username="jwt-refresh", email="jwt-refresh@example.com"
    )
    refresh = RefreshToken.for_user(user)
    # Act
    response = Client().post(
        "/api/token/refresh/",
        data=json.dumps({"refresh": str(refresh)}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {_expired_access_token(user)}",
    )
    # Assert
    assert response.status_code == 200


# EOF
