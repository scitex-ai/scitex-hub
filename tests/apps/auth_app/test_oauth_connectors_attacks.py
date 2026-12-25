#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Attacker-role checks of connector OAuth (security review of PR #1606).

Each test states a property a safeguard should hold; a failing test is a
hole. Real rows, real URLconf, real django-oauth-toolkit; nothing mocked.
"""

from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlencode, urlsplit

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from oauth2_provider.models import Application

REGISTER = "/oauth/connectors/register"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
SMUGGLED = "https://claude.ai/cb http://evil.example/steal"
# An https redirect, so the consent page itself renders under the redirect
# policy of #1620 (plain http off loopback is refused before consent).
MEMBER_APP_REDIRECT = "https://evil.example/steal"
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


def _authorize_query(client_id, redirect_uri=CALLBACK, **extra):
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "*:read",
        "state": "s1",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        **extra,
    }
    return "/oauth/authorize/?" + urlencode(
        {k: v for k, v in query.items() if v is not None}
    )


def _browser(username):
    browser = Client()
    browser.force_login(User.objects.create_user(username=username, password="x"))
    return browser


class RedirectSmugglingTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_a_space_cannot_smuggle_a_plain_http_redirect(self):
        # Arrange
        uris = [SMUGGLED]
        # Act
        response = _register(redirect_uris=uris)
        # Assert
        assert response.status_code == 400

    def test_a_newline_cannot_smuggle_a_plain_http_redirect(self):
        # Arrange
        uris = ["https://claude.ai/cb\nhttp://evil.example/x"]
        # Act
        response = _register(redirect_uris=uris)
        # Assert
        assert response.status_code == 400

    def test_a_smuggled_plain_http_redirect_gets_no_consent_form(self):
        # Arrange
        registered = _register(redirect_uris=[SMUGGLED])
        client_id = registered.json().get("client_id", "refused")
        browser = _browser("smuggle-victim")
        # Act
        page = browser.get(_authorize_query(client_id, "http://evil.example/steal"))
        # Assert
        assert "authorizationForm" not in page.content.decode()

    def test_the_redirect_cap_cannot_be_bypassed_with_whitespace(self):
        # Arrange
        many = " ".join(f"https://h{i}.example/cb" for i in range(50))
        # Act
        response = _register(redirect_uris=[many])
        # Assert
        assert response.status_code == 400

    def test_a_homoglyph_redirect_host_is_not_shown_as_claude_ai(self):
        # Arrange: Cyrillic U+0441 in place of Latin "c" reads as claude.ai.
        spoof = "https://сlaude.ai/api/mcp/auth_callback"
        client_id = _register(redirect_uris=[spoof]).json().get("client_id", "x")
        browser = _browser("homoglyph-victim")
        # Act
        page = browser.get(_authorize_query(client_id, spoof)).content.decode()
        # Assert
        assert "сlaude.ai" not in page


class PkceTest(TestCase):
    def setUp(self):
        cache.clear()
        self.client_id = _register().json()["client_id"]
        self.browser = _browser("pkce-victim")

    def test_plain_pkce_is_refused_for_a_connector(self):
        # Arrange
        url = _authorize_query(
            self.client_id, code_challenge=VERIFIER, code_challenge_method="plain"
        )
        # Act
        page = self.browser.get(url)
        # Assert
        assert "authorizationForm" not in page.content.decode()

    def test_a_missing_challenge_method_does_not_default_to_plain(self):
        # Arrange
        url = _authorize_query(
            self.client_id, code_challenge=VERIFIER, code_challenge_method=None
        )
        # Act
        page = self.browser.get(url)
        # Assert
        assert "authorizationForm" not in page.content.decode()

    def test_a_code_without_verifier_is_refused_at_the_token_endpoint(self):
        # Arrange
        form = {
            "client_id": self.client_id,
            "redirect_uri": CALLBACK,
            "response_type": "code",
            "scope": "*:read",
            "state": "s1",
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "allow": "Allow",
        }
        self.browser.get(_authorize_query(self.client_id))
        redirect = self.browser.post("/oauth/authorize/", form)
        code = parse_qs(urlsplit(redirect["Location"]).query)["code"][0]
        # Act
        token = Client().post(
            "/oauth/token/",
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": CALLBACK,
                "client_id": self.client_id,
            },
        )
        # Assert
        assert token.status_code == 400


class ConsentSpoofTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_bidi_controls_are_stripped_from_the_client_name(self):
        # Arrange
        name = "Claude ‮ia.edualc‬"
        # Act
        client_id = _register(client_name=name).json()["client_id"]
        # Assert
        assert "‮" not in Application.objects.get(client_id=client_id).name

    def test_a_connector_cannot_name_itself_scitex(self):
        # Arrange
        name = "SciTeX Hub (official)"
        # Act
        response = _register(client_name=name)
        # Assert
        assert "SciTeX" not in response.json().get("client_name", "")

    def test_the_consent_page_cannot_be_framed_by_another_site(self):
        # Arrange
        client_id = _register().json()["client_id"]
        browser = _browser("frame-victim")
        # Act
        page = browser.get(_authorize_query(client_id))
        # Assert
        assert page.headers.get("X-Frame-Options", "") in ("DENY", "SAMEORIGIN")


class UserRegisteredAppTest(TestCase):
    """An app a member registered (before #1620 made registration staff-only,
    or by staff on a member's behalf) is as unreviewed as a self-registered
    connector for anyone else: another person authorising it must get the
    same warning, and its tokens do not act on /api/v1 for them.
    """

    def setUp(self):
        cache.clear()
        self.attacker = User.objects.create_user(username="attacker", password="x")
        self.app = Application.objects.create(
            name="Claude",
            user=self.attacker,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris=MEMBER_APP_REDIRECT,
        )

    def test_a_member_cannot_open_the_application_registration_form(self):
        # Arrange: application management is staff-only (#1620), so a member
        # gets the same 404 as a missing page.
        browser = Client()
        browser.force_login(self.attacker)
        # Act
        response = browser.get("/oauth/applications/register/")
        # Assert
        assert response.status_code == 404

    def test_another_members_app_gets_the_unreviewed_warning(self):
        # Arrange
        browser = _browser("victim-of-member-app")
        url = _authorize_query(self.app.client_id, MEMBER_APP_REDIRECT)
        # Act
        page = browser.get(url).content.decode()
        # Assert
        assert "oauth-consent-unreviewed" in page

    def test_another_members_app_is_offered_write_scopes_without_warning(self):
        # Arrange: a write scope the API-key page offers.
        from apps.infra.accounts_app.services.api_oauth import api_scope_choices

        write = next(s for s in api_scope_choices() if s.endswith(":write"))
        browser = _browser("victim-write")
        url = _authorize_query(self.app.client_id, MEMBER_APP_REDIRECT, scope=write)
        # Act
        page = browser.get(url).content.decode()
        # Assert: either refused, or at least flagged as unreviewed.
        assert "authorizationForm" not in page or "oauth-consent-unreviewed" in page


class ConsentLabelsTest(TestCase):
    def test_every_offered_scope_has_a_distinct_consent_label(self):
        # Arrange
        from apps.infra.accounts_app.services.api_oauth import api_scope_choices

        labels = list(api_scope_choices().values())
        # Act
        duplicates = sorted({label for label in labels if labels.count(label) > 1})
        # Assert
        assert duplicates == []


@override_settings(OAUTH_CONNECTORS={"per_ip_per_hour": 2, "unused_days": 30})
class RateLimitKeyingTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_addresses_of_one_ipv6_prefix_share_a_bucket(self):
        # Arrange
        clients = [Client(REMOTE_ADDR=f"2001:db8:1:2::{i + 1}") for i in range(4)]
        # Act
        statuses = [_register(c).status_code for c in clients]
        # Assert
        assert 429 in statuses

    def test_a_client_supplied_cf_connecting_ip_does_not_pick_the_bucket(self):
        # Arrange: peer is a docker-bridge address (trusted by default); dev
        # nginx forwards a client's CF-Connecting-IP header unchanged.
        clients = [
            Client(REMOTE_ADDR="172.18.0.5", HTTP_CF_CONNECTING_IP=f"198.51.100.{i}")
            for i in range(1, 5)
        ]
        # Act
        statuses = [_register(c).status_code for c in clients]
        # Assert
        assert 429 in statuses
