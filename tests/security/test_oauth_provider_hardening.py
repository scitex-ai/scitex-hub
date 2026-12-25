"""The OAuth provider's application management, grants and redirect URIs.

Driven through real requests against django-oauth-toolkit's endpoints:

- ``/oauth/applications/...`` is staff-only (404 for members and visitors).
- The token endpoint accepts only the authorization-code grant and its
  refresh; password and client-credentials requests are unsupported.
- Redirect URIs are https, or http on a loopback host, at registration and at
  authorize time.
- The consent screen is always shown and names who registered the app.
- ``/oauth/userinfo/`` answers a token with no user without a server error.
- The first-party flow (authorization code + PKCE, then userinfo) still works.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone
from oauth2_provider.models import AccessToken, get_application_model

from apps.infra.auth_app.oauth_policy import redirect_uri_allowed
from tests.mfa_session import force_login_with_mfa

pytestmark = [pytest.mark.security, pytest.mark.django_db]

Application = get_application_model()
PASSWORD = "Correct-Horse-Battery-9"  # pragma: allowlist secret
CLIENT_SECRET = "s3cret-for-tests-only"  # pragma: allowlist secret
HTTPS_REDIRECT = "https://client.example/callback"


@pytest.fixture
def member():
    return User.objects.create_user(
        username="member", email="member@example.org", password=PASSWORD
    )


@pytest.fixture
def staff():
    return User.objects.create_user(
        username="staffer",
        email="staffer@example.org",
        password=PASSWORD,
        is_staff=True,
    )


def _client(user=None) -> Client:
    client = Client()
    if user is not None and user.is_staff:
        # Staff sessions pass the staff two-factor gate first.
        force_login_with_mfa(client, user)
    elif user is not None:
        client.force_login(user)
    return client


def _app(owner=None, *, grant=None, redirect_uris=HTTPS_REDIRECT, **extra):
    return Application.objects.create(
        name="Probe app",
        user=owner,
        client_type=Application.CLIENT_CONFIDENTIAL,
        client_secret=CLIENT_SECRET,
        authorization_grant_type=grant or Application.GRANT_AUTHORIZATION_CODE,
        redirect_uris=redirect_uris,
        **extra,
    )


def _pkce():
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def _authorize_params(app, redirect_uri, challenge, response_type="code"):
    return {
        "response_type": response_type,
        "client_id": app.client_id,
        "redirect_uri": redirect_uri,
        "scope": "profile email",
        "state": "st-1",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }


def _application_routes(app):
    pk = app.pk
    return [
        "/oauth/applications/",
        "/oauth/applications/register/",
        f"/oauth/applications/{pk}/",
        f"/oauth/applications/{pk}/update/",
        f"/oauth/applications/{pk}/delete/",
    ]


# -- application management is staff-only ----------------------------------------


@pytest.mark.parametrize("index", range(5))
def test_member_cannot_reach_application_management(member, index):
    # Arrange: the member's own application, so ownership is not what refuses.
    app = _app(member)
    route = _application_routes(app)[index]
    # Act
    response = _client(member).get(route)
    # Assert
    assert response.status_code == 404


@pytest.mark.parametrize("index", range(5))
def test_visitor_cannot_reach_application_management(member, index):
    # Arrange
    route = _application_routes(_app(member))[index]
    # Act
    response = _client().get(route)
    # Assert
    assert response.status_code == 404


def test_member_cannot_register_an_application_by_post(member):
    # Arrange
    client = _client(member)
    # Act
    client.post(
        "/oauth/applications/register/",
        {
            "name": "member app",
            "client_type": Application.CLIENT_CONFIDENTIAL,
            "authorization_grant_type": Application.GRANT_PASSWORD,
            "redirect_uris": "http://elsewhere.example/cb",
            "algorithm": "",
        },
    )
    # Assert
    assert not Application.objects.filter(name="member app").exists()


def test_staff_reaches_application_list(staff):
    # Arrange
    client = _client(staff)
    # Act
    response = client.get("/oauth/applications/")
    # Assert
    assert response.status_code == 200


def test_member_still_reaches_their_authorized_apps(member):
    # Arrange: where a person revokes the access they granted.
    client = _client(member)
    # Act
    response = client.get("/oauth/authorized_tokens/")
    # Assert
    assert response.status_code == 200


# -- registration form ------------------------------------------------------------


def _register(client, redirect_uris, grant=None):
    return client.post(
        "/oauth/applications/register/",
        {
            "name": f"staff app {redirect_uris}",
            "client_id": secrets.token_hex(8),
            "client_secret": CLIENT_SECRET,
            "client_type": Application.CLIENT_CONFIDENTIAL,
            "authorization_grant_type": grant or Application.GRANT_AUTHORIZATION_CODE,
            "redirect_uris": redirect_uris,
            "post_logout_redirect_uris": "",
            "allowed_origins": "",
            "algorithm": "",
        },
    )


def test_registration_refuses_http_redirect_to_another_host(staff):
    # Arrange
    client = _client(staff)
    # Act
    response = _register(client, "http://elsewhere.example/cb")
    # Assert: the form comes back with the error; nothing is stored.
    assert (response.status_code, Application.objects.count()) == (200, 0)


@pytest.mark.parametrize(
    "uri", ["http://127.0.0.1:8765/cb", "http://localhost:8765/cb", HTTPS_REDIRECT]
)
def test_registration_accepts_https_and_loopback_http(staff, uri):
    # Arrange
    client = _client(staff)
    # Act
    _register(client, uri)
    # Assert
    assert Application.objects.filter(redirect_uris=uri, user=staff).exists()


@pytest.mark.parametrize(
    "grant", [Application.GRANT_PASSWORD, Application.GRANT_CLIENT_CREDENTIALS]
)
def test_registration_refuses_other_grants(staff, grant):
    # Arrange
    client = _client(staff)
    # Act
    response = _register(client, HTTPS_REDIRECT, grant=grant)
    # Assert: the form comes back with the error; nothing is stored.
    assert (response.status_code, Application.objects.count()) == (200, 0)


@pytest.mark.parametrize(
    "uri,allowed",
    [
        ("https://client.example/cb", True),
        ("http://localhost/cb", True),
        ("http://127.0.0.1:9000/cb", True),
        ("http://[::1]:9000/cb", True),
        ("http://client.example/cb", False),
        ("http://localhost.client.example/cb", False),
        ("http://127.0.0.1.client.example/cb", False),
        ("ftp://client.example/cb", False),
        ("not a url", False),
    ],
)
def test_redirect_uri_policy(uri, allowed):
    # Arrange
    candidate = uri
    # Act
    result = redirect_uri_allowed(candidate)
    # Assert
    assert result is allowed


# -- grants ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "grant,data",
    [
        (Application.GRANT_PASSWORD, {"username": "member", "password": PASSWORD}),
        (Application.GRANT_CLIENT_CREDENTIALS, {}),
    ],
)
def test_token_endpoint_refuses_non_code_grants(member, grant, data):
    # Arrange: an application row that records the grant (as an old row could).
    app = _app(member, grant=grant)
    grant_type = (
        "password" if grant == Application.GRANT_PASSWORD else "client_credentials"
    )
    # Act
    response = _client().post(
        "/oauth/token/",
        {
            "grant_type": grant_type,
            "client_id": app.client_id,
            "client_secret": CLIENT_SECRET,
            "scope": "profile email",
            **data,
        },
    )
    # Assert
    assert (response.status_code, response.json().get("error")) == (
        400,
        "unsupported_grant_type",
    )


def test_password_grant_issues_no_token(member):
    # Arrange
    app = _app(member, grant=Application.GRANT_PASSWORD)
    # Act
    _client().post(
        "/oauth/token/",
        {
            "grant_type": "password",
            "client_id": app.client_id,
            "client_secret": CLIENT_SECRET,
            "username": "member",
            "password": PASSWORD,
        },
    )
    # Assert
    assert not AccessToken.objects.filter(user=member).exists()


def test_implicit_response_type_is_refused(member, staff):
    # Arrange
    app = _app(staff)
    _verifier, challenge = _pkce()
    params = _authorize_params(app, HTTPS_REDIRECT, challenge, response_type="token")
    # Act
    response = _client(member).get("/oauth/authorize/", params)
    # Assert: no token handed out in a redirect fragment.
    assert "access_token" not in response.get("Location", "")


# -- redirect URIs at authorize time -----------------------------------------------


def test_authorize_refuses_http_redirect_to_another_host(member, staff):
    # Arrange: a row carrying such a URI (registered before the policy).
    uri = "http://elsewhere.example/cb"
    app = _app(staff, redirect_uris=uri)
    _verifier, challenge = _pkce()
    # Act
    response = _client(member).get(
        "/oauth/authorize/", _authorize_params(app, uri, challenge)
    )
    # Assert: an error page, never a redirect to that host.
    assert (response.status_code, response.get("Location")) == (400, None)


def test_authorize_refuses_default_http_redirect_to_another_host(member, staff):
    # Arrange: no redirect_uri in the request, so the registered one is used.
    app = _app(staff, redirect_uris="http://elsewhere.example/cb")
    _verifier, challenge = _pkce()
    params = _authorize_params(app, "", challenge)
    del params["redirect_uri"]
    # Act
    response = _client(member).get("/oauth/authorize/", params)
    # Assert
    assert response.get("Location") is None


def test_authorize_accepts_loopback_http_redirect(member, staff):
    # Arrange
    uri = "http://127.0.0.1:8765/cb"
    app = _app(staff, redirect_uris=uri)
    _verifier, challenge = _pkce()
    # Act
    response = _client(member).get(
        "/oauth/authorize/", _authorize_params(app, uri, challenge)
    )
    # Assert: the consent screen.
    assert response.status_code == 200


# -- consent screen ----------------------------------------------------------------


def _consent_page(member, app):
    _verifier, challenge = _pkce()
    return _client(member).get(
        "/oauth/authorize/", _authorize_params(app, HTTPS_REDIRECT, challenge)
    )


def test_consent_names_scitex_for_a_staff_registered_app(member, staff):
    # Arrange
    app = _app(staff)
    # Act
    response = _consent_page(member, app)
    # Assert
    assert "<strong>SciTeX</strong>" in response.content.decode()


def test_consent_names_the_member_who_registered_the_app(member):
    # Arrange
    owner = User.objects.create_user(username="appmaker", password=PASSWORD)
    # Act
    response = _consent_page(member, _app(owner))
    # Assert
    assert "<strong>appmaker</strong>" in response.content.decode()


def test_consent_does_not_claim_scitex_for_an_ownerless_app(member):
    # Arrange
    app = _app(None)
    # Act
    response = _consent_page(member, app)
    # Assert
    assert "<strong>SciTeX</strong>" not in response.content.decode()


def test_consent_is_shown_again_after_an_earlier_approval(member, staff):
    # Arrange: an earlier, still valid approval of the same app.
    app = _app(staff)
    AccessToken.objects.create(
        user=member,
        application=app,
        token=secrets.token_hex(16),
        scope="profile email",
        expires=timezone.now() + timedelta(hours=1),
    )
    # Act
    response = _consent_page(member, app)
    # Assert
    assert response.status_code == 200


# -- userinfo ----------------------------------------------------------------------


def test_userinfo_with_a_userless_token_is_not_a_server_error(staff):
    # Arrange
    token = AccessToken.objects.create(
        user=None,
        application=_app(staff),
        token=secrets.token_hex(16),
        scope="profile email",
        expires=timezone.now() + timedelta(hours=1),
    )
    # Act
    response = _client().get(
        "/oauth/userinfo/", HTTP_AUTHORIZATION=f"Bearer {token.token}"
    )
    # Assert
    assert response.status_code == 401


# -- the first-party flow keeps working --------------------------------------------


def _code_flow(member, app, redirect_uri=HTTPS_REDIRECT):
    verifier, challenge = _pkce()
    client = _client(member)
    params = _authorize_params(app, redirect_uri, challenge)
    consent = client.get("/oauth/authorize/", params)
    assert consent.status_code == 200
    approved = client.post(
        "/oauth/authorize/",
        {**params, "scope": "profile email", "allow": "Allow"},
    )
    location = urlsplit(approved["Location"])
    code = parse_qs(location.query)["code"][0]
    return _client().post(
        "/oauth/token/",
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": app.client_id,
            "client_secret": CLIENT_SECRET,
            "code_verifier": verifier,
        },
    )


def test_authorization_code_with_pkce_reaches_userinfo(member, staff):
    # Arrange
    tokens = _code_flow(member, _app(staff)).json()
    # Act
    response = _client().get(
        "/oauth/userinfo/", HTTP_AUTHORIZATION=f"Bearer {tokens['access_token']}"
    )
    # Assert
    assert response.json()["sub"] == str(member.pk)


def test_refresh_token_grant_still_works(member, staff):
    # Arrange
    app = _app(staff)
    tokens = _code_flow(member, app).json()
    # Act
    response = _client().post(
        "/oauth/token/",
        {
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": app.client_id,
            "client_secret": CLIENT_SECRET,
        },
    )
    # Assert
    assert "access_token" in response.json()


def test_loopback_client_completes_the_flow(member, staff):
    # Arrange
    uri = "http://127.0.0.1:8765/cb"
    app = _app(staff, redirect_uris=uri)
    # Act
    response = _code_flow(member, app, redirect_uri=uri)
    # Assert
    assert "access_token" in response.json()
