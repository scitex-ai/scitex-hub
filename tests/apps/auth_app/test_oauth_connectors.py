#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Remote MCP connectors register themselves (RFC 7591) under safeguards.

A connector (Claude custom connector, ChatGPT app, mcp-remote) registers at
/oauth/connectors/register, then signs the person in through /oauth/. The
safeguards (``auth_app.oauth_connectors.service``): a public client only,
authorization code only, https or loopback redirects, /api/v1 scopes only
(never full access), consent always shown naming the client and redirect host,
per-IP rate limit, unused clients expire, staff revoke in the admin.

Real database rows, the real URLconf and django-oauth-toolkit; nothing mocked.
"""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from oauth2_provider.models import AccessToken, Application

from apps.infra.auth_app.oauth_connectors.models import ConnectorClient
from apps.infra.auth_app.oauth_connectors.service import (
    Refused,
    check_redirect_uri,
    expire_unused,
)

REGISTER = "/oauth/connectors/register"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 64
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest())
    .rstrip(b"=")
    .decode()
)


def _register(client=None, **metadata):
    body = {"client_name": "Claude", "redirect_uris": [CALLBACK], **metadata}
    return (client or Client()).post(
        REGISTER, json.dumps(body), content_type="application/json"
    )


@pytest.mark.parametrize(
    "uri",
    [
        "https://claude.ai/api/mcp/auth_callback",
        "https://chatgpt.com/connector_platform_oauth_redirect",
        "http://localhost:33418/oauth/callback",
        "http://127.0.0.1:8765/callback",
        "http://[::1]:9000/cb",
    ],
)
def test_https_and_loopback_redirects_are_accepted(uri):
    # Arrange / Act
    accepted = check_redirect_uri(uri)
    # Assert
    assert accepted == uri


@pytest.mark.parametrize(
    "uri",
    [
        "http://evil.example/cb",
        "myapp://callback",
        "javascript:alert(1)",
        "https://claude.ai/cb#frag",
        "https://user:pw@claude.ai/cb",
        "",
    ],
)
def test_other_redirects_are_refused(uri):
    # Arrange / Act / Assert
    with pytest.raises(Refused):
        check_redirect_uri(uri)


@pytest.mark.django_db
def test_every_consent_scope_label_is_distinct():
    # Arrange: the consent screen lists scopes flat, so two scopes with one
    # label ("Read jobs" for compute:jobs:read and dataset:jobs:read) would
    # read as a duplicate and hide which access is granted.
    from apps.infra.accounts_app.services.api_oauth import api_scope_choices

    labels = list(api_scope_choices().values())
    # Act
    duplicates = sorted({label for label in labels if labels.count(label) > 1})
    # Assert
    assert duplicates == []


@pytest.mark.django_db
def test_a_package_scope_label_names_its_package():
    # Arrange
    from apps.infra.accounts_app.services.api_oauth import api_scope_choices

    choices = api_scope_choices()
    # Act
    jobs = {
        s: choices[s]
        for s in ("compute:jobs:read", "dataset:jobs:read")
        if s in choices
    }
    # Assert
    assert len(set(jobs.values())) == len(jobs)


class RegistrationTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_registration_creates_a_public_authorization_code_client(self):
        # Arrange / Act
        response = _register()
        application = Application.objects.get(client_id=response.json()["client_id"])
        # Assert
        assert (
            response.status_code,
            application.client_type,
            application.authorization_grant_type,
            application.skip_authorization,
            response.json()["token_endpoint_auth_method"],
            "client_secret" in response.json(),
        ) == (201, "public", "authorization-code", False, "none", False)

    def test_registration_marks_the_client_as_a_connector(self):
        # Arrange / Act
        client_id = _register().json()["client_id"]
        # Assert
        assert ConnectorClient.objects.filter(application__client_id=client_id).exists()

    def test_a_confidential_client_is_refused(self):
        # Arrange / Act
        response = _register(token_endpoint_auth_method="client_secret_basic")
        # Assert
        assert (response.status_code, Application.objects.count()) == (400, 0)

    def test_other_grant_types_are_refused(self):
        # Arrange / Act
        response = _register(grant_types=["client_credentials"])
        # Assert
        assert (response.status_code, response.json()["error"]) == (
            400,
            "invalid_client_metadata",
        )

    def test_a_plain_http_redirect_is_refused(self):
        # Arrange / Act
        response = _register(redirect_uris=["http://evil.example/cb"])
        # Assert
        assert (response.status_code, response.json()["error"]) == (
            400,
            "invalid_redirect_uri",
        )

    @override_settings(OAUTH_CONNECTORS={"per_ip_per_hour": 2})
    def test_registrations_are_rate_limited_per_ip(self):
        # Arrange
        client = Client(REMOTE_ADDR="203.0.113.7")
        # Act
        statuses = [_register(client).status_code for _ in range(3)]
        # Assert
        assert statuses == [201, 201, 429]

    def test_the_server_metadata_names_the_registration_endpoint(self):
        # Arrange / Act
        doc = Client().get("/.well-known/oauth-authorization-server/oauth").json()
        # Assert
        assert doc["registration_endpoint"].endswith(REGISTER)

    def test_the_resource_metadata_lists_only_v1_scopes(self):
        # Arrange / Act
        doc = (
            Client().get("/.well-known/oauth-protected-resource/api/v1/mcp/auth").json()
        )
        # Assert
        assert (
            "*:read" in doc["scopes_supported"],
            "openid" in doc["scopes_supported"],
        ) == (
            True,
            False,
        )


class ConsentTest(TestCase):
    """The authorize step of a self-registered connector."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="consent-member", password="x")

    def setUp(self):
        cache.clear()
        self.client_id = _register().json()["client_id"]
        self.browser = Client()
        self.browser.force_login(self.user)

    def _authorize(self, scope="*:read", **extra):
        query = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": CALLBACK,
            "scope": scope,
            "state": "s1",
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            **extra,
        }
        return self.browser.get("/oauth/authorize/?" + urlencode(query))

    def test_consent_names_the_client_and_its_redirect_host(self):
        # Arrange / Act
        page = self._authorize().content.decode()
        # Assert
        assert (
            "Claude" in page,
            "claude.ai" in page,
            "oauth-consent-unreviewed" in page,
        ) == (
            True,
            True,
            True,
        )

    def test_consent_is_shown_even_when_the_client_asks_to_skip_it(self):
        # Arrange: an earlier grant exists; approval_prompt=auto would skip.
        AccessToken.objects.create(
            user=self.user,
            application=Application.objects.get(client_id=self.client_id),
            token="earlier-grant",
            scope="*:read",
            expires=timezone.now() + timedelta(hours=1),
        )
        # Act
        response = self._authorize(approval_prompt="auto")
        # Assert
        assert (response.status_code, "oauth-consent" in response.content.decode()) == (
            200,
            True,
        )

    def test_full_access_cannot_be_requested(self):
        # Arrange / Act
        response = self._authorize(scope="*")
        # Assert: sent back with invalid_scope, no consent form offered.
        assert (
            response.status_code,
            "error=invalid_scope" in response["Location"],
        ) == (
            302,
            True,
        )

    def test_openid_scopes_are_not_offered_to_a_connector(self):
        # Arrange / Act
        response = self._authorize(scope="openid email")
        # Assert
        assert (
            response.status_code,
            "error=invalid_scope" in response["Location"],
        ) == (
            302,
            True,
        )

    def test_allowing_then_exchanging_the_code_yields_a_v1_token(self):
        # Arrange
        page = self._authorize(scope="hub:projects:read")
        form = {
            "client_id": self.client_id,
            "redirect_uri": CALLBACK,
            "response_type": "code",
            "scope": "hub:projects:read",
            "state": "s1",
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "allow": "Allow",
        }
        assert page.status_code == 200
        # Act
        redirect = self.browser.post("/oauth/authorize/", form)
        code = parse_qs(urlsplit(redirect["Location"]).query)["code"][0]
        token = Client().post(
            "/oauth/token/",
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": CALLBACK,
                "client_id": self.client_id,
                "code_verifier": VERIFIER,
            },
        )
        # Assert
        assert (token.status_code, token.json()["scope"]) == (200, "hub:projects:read")

    def test_issuing_a_token_marks_the_client_used(self):
        # Arrange
        self.test_allowing_then_exchanging_the_code_yields_a_v1_token()
        # Act
        client = ConnectorClient.objects.get(application__client_id=self.client_id)
        # Assert
        assert client.last_used_at is not None


class ExpiryTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_a_client_unused_for_30_days_is_deleted_with_its_tokens(self):
        # Arrange
        client_id = _register().json()["client_id"]
        later = timezone.now() + timedelta(days=31)
        # Act
        removed = expire_unused(now=later)
        # Assert
        assert (removed, Application.objects.filter(client_id=client_id).exists()) == (
            1,
            False,
        )

    def test_a_recently_used_client_is_kept(self):
        # Arrange
        client_id = _register().json()["client_id"]
        ConnectorClient.objects.filter(application__client_id=client_id).update(
            last_used_at=timezone.now() + timedelta(days=20)
        )
        # Act
        removed = expire_unused(now=timezone.now() + timedelta(days=31))
        # Assert
        assert removed == 0

    def test_a_first_party_client_is_never_expired(self):
        # Arrange
        Application.objects.create(
            name="orochi",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris="https://orochi.scitex.ai/cb",
        )
        # Act
        expire_unused(now=timezone.now() + timedelta(days=365))
        # Assert
        assert Application.objects.filter(name="orochi").exists()


class StaffAdminTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_staff_revoke_deletes_the_client(self):
        # Arrange
        from django.contrib.admin.sites import site

        from apps.infra.auth_app.admin import revoke_connector_clients

        client_id = _register().json()["client_id"]
        admin = site._registry[ConnectorClient]

        class _Request:
            pass

        messages = []
        admin.message_user = lambda request, text: messages.append(text)
        # Act
        revoke_connector_clients(
            admin,
            _Request(),
            ConnectorClient.objects.filter(application__client_id=client_id),
        )
        # Assert
        assert Application.objects.filter(client_id=client_id).exists() is False


class OriginTest(TestCase):
    """Hosted MCP accepts the known connector web origins, refuses others."""

    def _post(self, origin):
        return Client().post(
            "/api/v1/mcp",
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
            content_type="application/json",
            HTTP_ACCEPT="application/json, text/event-stream",
            HTTP_ORIGIN=origin,
        )

    def test_known_connector_origins_are_accepted(self):
        # Arrange / Act
        statuses = [
            self._post(o).status_code
            for o in ("https://claude.ai", "https://chatgpt.com")
        ]
        # Assert
        assert statuses == [200, 200]

    def test_an_unknown_origin_is_refused(self):
        # Arrange / Act
        response = self._post("https://evil.example")
        # Assert
        assert response.status_code == 403


class RegistrationSwitchTest(TestCase):
    """Self-registration is OFF unless the deployment turns it on."""

    def setUp(self):
        cache.clear()

    @override_settings(OAUTH_CONNECTOR_REGISTRATION_ENABLED=False)
    def test_registration_is_refused_while_switched_off(self):
        # Arrange / Act
        response = _register()
        # Assert
        assert (response.status_code, Application.objects.count()) == (404, 0)

    @override_settings(OAUTH_CONNECTOR_REGISTRATION_ENABLED=False)
    def test_metadata_names_no_registration_endpoint_while_off(self):
        # Arrange / Act
        doc = Client().get("/.well-known/oauth-authorization-server/oauth").json()
        # Assert
        assert "registration_endpoint" not in doc

    def test_the_default_setting_is_off(self):
        # Arrange
        from config.settings import settings_auth

        # Act
        enabled = settings_auth.OAUTH_CONNECTOR_REGISTRATION_ENABLED
        # Assert
        assert enabled is False

    def test_metadata_advertises_only_s256(self):
        # Arrange / Act
        doc = Client().get("/.well-known/oauth-authorization-server/oauth").json()
        # Assert
        assert doc["code_challenge_methods_supported"] == ["S256"]


class NameRulesTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_a_vendor_name_is_kept_on_that_vendors_host(self):
        # Arrange / Act
        response = _register(client_name="Claude")
        # Assert
        assert (response.status_code, response.json()["client_name"]) == (201, "Claude")

    def test_a_vendor_name_on_another_https_host_is_refused(self):
        # Arrange / Act
        response = _register(
            client_name="ChatGPT", redirect_uris=["https://elsewhere.example/cb"]
        )
        # Assert
        assert response.status_code == 400

    def test_a_local_app_claiming_a_vendor_is_shown_neutrally(self):
        # Arrange / Act
        response = _register(
            client_name="Claude Code", redirect_uris=["http://localhost:33418/cb"]
        )
        # Assert
        assert response.json()["client_name"] == "AI app on this computer"

    def test_a_non_ascii_redirect_host_is_refused(self):
        # Arrange / Act
        response = _register(redirect_uris=["https://exämple.com/cb"])
        # Assert
        assert response.status_code == 400

    def test_stored_redirect_uris_are_one_per_line(self):
        # Arrange
        uris = ["https://claude.ai/a", "https://claude.ai/b"]
        # Act
        client_id = _register(redirect_uris=uris).json()["client_id"]
        # Assert
        stored = Application.objects.get(client_id=client_id).redirect_uris
        assert stored.split("\n") == uris


@override_settings(OAUTH_CONNECTORS={"per_ip_per_hour": 100, "global_per_hour": 2})
class GlobalRateLimitTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_the_total_hourly_cap_holds_across_addresses(self):
        # Arrange
        clients = [Client(REMOTE_ADDR=f"203.0.113.{i}") for i in range(1, 4)]
        # Act
        statuses = [_register(c).status_code for c in clients]
        # Assert
        assert statuses == [201, 201, 429]


class ConsentHeadersTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_the_consent_page_forbids_framing_by_csp(self):
        # Arrange
        client_id = _register().json()["client_id"]
        browser = Client()
        browser.force_login(User.objects.create_user(username="csp-member"))
        query = urlencode(
            {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": CALLBACK,
                "scope": "*:read",
                "state": "s",
                "code_challenge": CHALLENGE,
                "code_challenge_method": "S256",
            }
        )
        # Act
        page = browser.get("/oauth/authorize/?" + query)
        # Assert
        assert (
            page["X-Frame-Options"],
            page["Content-Security-Policy"],
        ) == ("DENY", "frame-ancestors 'none'")


class NameAllowlistTest(TestCase):
    """A client_name may hold only Latin, digits, ASCII punctuation and
    Japanese, so no look-alike letter of another script can slip past the
    vendor check (cases from the security re-review)."""

    def setUp(self):
        cache.clear()

    def _status(self, name):
        return _register(
            client_name=name, redirect_uris=["https://evil.example/cb"]
        ).status_code

    def test_lisu_only_claude_is_refused(self):
        # Arrange: Lisu letters that read as CLAUDE.
        name = "\ua4da\ua4e1\ua4ee\ua4f4\ua4d3\ua4f0"
        # Act / Assert
        assert self._status(name) == 400

    def test_latin_plus_lisu_scitex_is_refused(self):
        # Arrange: Lisu TA (U+A4D4) for T.
        name = "Sci\ua4d4eX"
        # Act / Assert
        assert self._status(name) == 400

    def test_latin_plus_lisu_claude_is_refused(self):
        # Arrange: Lisu CHA (U+A4DA) for C.
        name = "\ua4dalaude"
        # Act / Assert
        assert self._status(name) == 400

    def test_greek_only_openai_is_refused(self):
        # Arrange: Greek capitals reading as OPENAI.
        name = "\u039f\u03a1\u0395\u039d\u0391\u0399"
        # Act / Assert
        assert self._status(name) == 400

    def test_greek_cyrillic_mix_scitex_is_refused(self):
        # Arrange: Cyrillic DZE + Greek capitals.
        name = "\u0405\u03f9\u0399\u03a4\u0395\u03a7"
        # Act / Assert
        assert self._status(name) == 400

    def test_cyrillic_look_alike_of_claude_is_refused(self):
        # Arrange: Cyrillic U+0421 in place of Latin "C".
        name = "\u0421laude"
        # Act / Assert
        assert self._status(name) == 400

    def test_greek_look_alike_of_scitex_is_refused(self):
        # Arrange: Greek U+03A4 in place of Latin "T".
        name = "Sci\u03a4eX"
        # Act / Assert
        assert self._status(name) == 400

    def test_cherokee_mixed_is_refused(self):
        # Arrange: Cherokee U+13DF in place of "C".
        name = "\u13dflaude"
        # Act / Assert
        assert self._status(name) == 400

    def test_a_japanese_name_is_kept(self):
        # Arrange
        name = "研究用エージェント"
        # Act
        response = _register(
            client_name=name, redirect_uris=["https://agent.example/cb"]
        )
        # Assert
        assert (response.status_code, response.json()["client_name"]) == (201, name)

    def test_a_japanese_and_latin_name_is_kept(self):
        # Arrange
        name = "研究用 Agent ツール"
        # Act
        response = _register(
            client_name=name, redirect_uris=["https://agent.example/cb"]
        )
        # Assert
        assert (response.status_code, response.json()["client_name"]) == (201, name)

    def test_an_accented_vendor_name_still_meets_the_vendor_check(self):
        # Arrange: Latin-1 letters are allowed, and read without accents.
        name = "Cl\u00e1ude"
        # Act / Assert
        assert self._status(name) == 400


@override_settings(OAUTH_CONNECTORS={"per_ip_per_hour": 2, "global_per_hour": 5})
class FloodDoesNotExhaustTheTotalTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_two_flooding_addresses_cannot_lock_a_third_out(self):
        # Arrange
        for ip in ("198.51.100.1", "198.51.100.2"):
            for _ in range(20):
                _register(Client(REMOTE_ADDR=ip))
        # Act
        response = _register(Client(REMOTE_ADDR="203.0.113.77"))
        # Assert
        assert response.status_code == 201

    def test_a_flooding_address_cannot_lock_others_out(self):
        # Arrange: one address sends far more than both caps.
        flooder = Client(REMOTE_ADDR="198.51.100.9")
        for _ in range(20):
            _register(flooder)
        # Act
        response = _register(Client(REMOTE_ADDR="203.0.113.50"))
        # Assert
        assert response.status_code == 201


class PkceExemptionTest(TestCase):
    """#1620's exemption for confidential first-party clients still holds."""

    def setUp(self):
        cache.clear()
        self.browser = Client()
        self.browser.force_login(User.objects.create_user(username="pkce-member"))
        self.first_party = Application.objects.create(
            name="First party",
            user=User.objects.create_user(username="pkce-staff", is_staff=True),
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris="https://first.example/cb",
        )

    def _authorize(self, client_id, redirect_uri):
        query = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid",
            "state": "s",
        }
        return self.browser.get("/oauth/authorize/?" + urlencode(query))

    def test_an_exempt_confidential_client_works_without_pkce(self):
        # Arrange
        exempt = frozenset({self.first_party.client_id})
        # Act
        with override_settings(OAUTH_PKCE_EXEMPT_CLIENT_IDS=exempt):
            page = self._authorize(
                self.first_party.client_id, "https://first.example/cb"
            )
        # Assert
        assert "authorizationForm" in page.content.decode()

    def test_a_connector_still_needs_pkce(self):
        # Arrange
        client_id = _register().json()["client_id"]
        # Act
        page = self._authorize(client_id, CALLBACK)
        # Assert
        assert "authorizationForm" not in page.content.decode()


class StaffAppConsentTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_a_staff_app_not_allowlisted_is_named_scitex_and_not_reviewed(self):
        # Arrange
        staff = User.objects.create_user(username="consent-staff", is_staff=True)
        app = Application.objects.create(
            name="Staff tool",
            user=staff,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris="https://staff-tool.example/cb",
        )
        browser = Client()
        browser.force_login(User.objects.create_user(username="consent-member-2"))
        query = urlencode(
            {
                "response_type": "code",
                "client_id": app.client_id,
                "redirect_uri": "https://staff-tool.example/cb",
                "scope": "*:read",
                "state": "s",
                "code_challenge": CHALLENGE,
                "code_challenge_method": "S256",
            }
        )
        # Act
        page = browser.get("/oauth/authorize/?" + query).content.decode()
        # Assert
        owner = page.split('data-testid="oauth-consent-owner"')[1].split("</p>")[0]
        assert ("SciTeX" in owner, "not reviewed" in page) == (True, True)


VENDOR_LOOK_ALIKES = [
    # ASCII
    "CIaude",
    "C1aude",
    "C|aude",
    "0penAI",
    "OpenAl",
    "Anthropic Gernini",
    # Latin-1
    "ØpenAI",
    "Anthrøpic",
    "CLAUÐE",
    "Clauðe",
    "ChatGÞT",
    "Clæude",
    # Japanese characters standing in for letters
    "〇penAI",
    "C丨aude",
    "OpenA丨",
    "OpenA工",
    "匛laude",
    "ChatGP丅",
    # vendor names in katakana (full and half width)
    "クロード",
    "オープンエーアイ",
    "アンソロピック",
    "チャットジーピーティー",
    "ｸﾛｰﾄﾞ",
    "クロ・ード",
    # katakana variants: kanji one / full-width dash for the long mark, Hiragana
    "クロ\u4e00ド",
    "クロ\uff0dド",
    "くろーど",
    # digits and symbols read as letters, sharp s
    "Cl4ude",
    "Claud3",
    "Cl@ude",
    "Micro5oft",
    "Goo9le",
    "Micro\u00dfoft",
    # a vendor name pushed past the display cut
    "A" * 95 + " Claude",
]

LEGIT_NAMES = [
    "My research assistant",
    "研究アシスタント",
    "Café Bot",
    "Mimir",
    "Firmin",
    "Dial in",
    "Lab notebook 2",
    "Ollie's helper",
    "研究用 Agent ツール",
]


@pytest.mark.django_db
@pytest.mark.parametrize("name", VENDOR_LOOK_ALIKES)
def test_a_vendor_look_alike_name_is_refused(name):
    # Arrange
    cache.clear()
    # Act
    response = _register(client_name=name, redirect_uris=["https://evil.example/cb"])
    # Assert
    assert response.status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize("name", LEGIT_NAMES)
def test_an_ordinary_name_is_kept(name):
    # Arrange
    cache.clear()
    # Act
    response = _register(client_name=name, redirect_uris=["https://agent.example/cb"])
    # Assert
    assert (response.status_code, response.json().get("client_name")) == (201, name)


def test_an_encoded_redirect_host_is_refused():
    # Arrange / Act / Assert
    with pytest.raises(Refused):
        check_redirect_uri("https://claude.ai%2eevil.example/cb")


@override_settings(
    OAUTH_CONNECTOR_REGISTRATION_ENABLED=True, OAUTH_CONNECTOR_PROXY_PEERS=()
)
def test_registration_without_proxy_peers_warns_at_startup():
    # Arrange
    from apps.infra.auth_app.oauth_connectors.checks import (
        PEERS_MISSING,
        connector_proxy_peers_check,
    )

    # Act
    ids = [w.id for w in connector_proxy_peers_check()]
    # Assert
    assert ids == [PEERS_MISSING]


@override_settings(
    OAUTH_CONNECTOR_REGISTRATION_ENABLED=True,
    OAUTH_CONNECTOR_PROXY_PEERS=("172.18.0.0/16",),
)
def test_registration_with_proxy_peers_does_not_warn():
    # Arrange
    from apps.infra.auth_app.oauth_connectors.checks import connector_proxy_peers_check

    # Act
    warnings = connector_proxy_peers_check()
    # Assert
    assert warnings == []


class NameLengthCapTest(TestCase):
    """client_name is capped before any normalisation or vendor check."""

    def setUp(self):
        cache.clear()

    def test_a_name_over_1000_characters_is_refused(self):
        # Arrange
        name = "a" * 1001
        # Act
        response = _register(
            client_name=name, redirect_uris=["https://agent.example/cb"]
        )
        # Assert
        assert (response.status_code, response.json()["error"]) == (
            400,
            "invalid_client_metadata",
        )

    def test_a_name_of_1000_characters_is_accepted(self):
        # Arrange
        name = "a" * 1000
        # Act
        response = _register(
            client_name=name, redirect_uris=["https://agent.example/cb"]
        )
        # Assert
        assert response.status_code == 201

    def test_the_cap_applies_before_folding(self):
        # Arrange: a long name that would otherwise only be checked after NFKC.
        from apps.infra.auth_app.oauth_connectors import service

        calls = []
        original = service.unicodedata.normalize

        def counting(form, text):
            calls.append(form)
            return original(form, text)

        service.unicodedata.normalize = counting
        # Act
        try:
            with pytest.raises(Refused):
                service.clean_client_name("x" * 1001, ["https://agent.example/cb"])
        finally:
            service.unicodedata.normalize = original
        # Assert
        assert calls == []
