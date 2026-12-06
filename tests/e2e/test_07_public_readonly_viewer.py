#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only public viewer over real HTTP against a running hub.

What a signed-out visitor and a signed-in non-member can reach:

* the PUBLIC showcase's guided demo (``/demo/``) and its Live Paper
  (``/<owner>/<slug>/live/``), with claims that carry their source hash;
* a PRIVATE project only as the same 404 a missing project gets;
* no write: every write method answers 405, and endpoints that write,
  re-verify or reach beyond the bundle answer 404, for everyone.

Environment:

* ``SCITEX_BASE_URL``               the hub under test;
* ``SCITEX_E2E_SHOWCASE_PROJECT``   public showcase ``owner/slug``
  (default ``ywatanabe/example-project-mnist``);
* ``SCITEX_E2E_PRIVATE_PROJECT``    a PRIVATE ``owner/slug`` the E2E user is
  not a member of (the private checks skip without it);
* ``SCITEX_E2E_TEST_USER`` / ``SCITEX_E2E_TEST_PASS`` for the signed-in
  non-member (those checks skip without a password).
"""

import json
import os

import pytest
import requests

SHOWCASE = os.getenv("SCITEX_E2E_SHOWCASE_PROJECT", "ywatanabe/example-project-mnist")
PRIVATE = os.getenv("SCITEX_E2E_PRIVATE_PROJECT", "").strip()

WRITE_PROBES = (
    ("POST", "api/comments"),
    ("POST", "api/event-log"),
    ("POST", "api/claim/verify"),
    ("POST", "api/claims/verify"),
    ("PUT", ""),
    ("DELETE", "api/claims"),
)
NOT_SERVED = (
    "api/comments",
    "api/claim/verify",
    "api/claims/verify",
    "api/event-log",
    "api/port/figure/x",
)


def _anon():
    session = requests.Session()
    session.verify = False
    return session


def _live(base_url, project, endpoint=""):
    return f"{base_url}/{project}/live/{endpoint}"


def _require_private():
    if not PRIVATE:
        pytest.skip("SCITEX_E2E_PRIVATE_PROJECT is not set")


def _member_free_session(authenticated_session, test_credentials):
    if not test_credentials["password"]:
        pytest.skip("SCITEX_E2E_TEST_PASS is not set")
    if SHOWCASE.split("/", 1)[0] == test_credentials["username"]:
        pytest.skip("the E2E user owns the showcase; not a non-member")
    return authenticated_session


class TestSignedOutVisitor:
    def test_guided_demo_renders(self, base_url):
        # Arrange
        session = _anon()
        # Act
        response = session.get(f"{base_url}/demo/", allow_redirects=False)
        # Assert
        assert response.status_code == 200

    def test_guided_demo_embeds_the_showcase_live_paper(self, base_url):
        # Arrange
        session = _anon()
        # Act
        body = session.get(f"{base_url}/demo/").text
        # Assert
        assert f'src="/apps/live-paper/?project={SHOWCASE}&amp;embed=1"' in body

    def test_showcase_live_paper_renders(self, base_url):
        # Arrange
        session = _anon()
        # Act
        response = session.get(_live(base_url, SHOWCASE), allow_redirects=False)
        # Assert
        assert response.status_code == 200

    def test_showcase_claims_carry_source_hashes(self, base_url):
        # Arrange
        session = _anon()
        # Act
        claims = session.get(_live(base_url, SHOWCASE, "api/claims")).json()["claims"]
        # Assert
        assert claims and all(claim.get("source_hash") for claim in claims)

    def test_showcase_pdf_is_served(self, base_url):
        # Arrange
        session = _anon()
        # Act
        response = session.get(_live(base_url, SHOWCASE, "api/pdf"))
        # Assert
        assert response.headers.get("Content-Type", "").startswith("application/pdf")

    @pytest.mark.parametrize("method,endpoint", WRITE_PROBES)
    def test_write_methods_are_refused(self, base_url, method, endpoint):
        # Arrange
        session = _anon()
        # Act
        response = session.request(
            method,
            _live(base_url, SHOWCASE, endpoint),
            data=json.dumps({"comment": {"body": "probe"}}),
            headers={"Content-Type": "application/json"},
            allow_redirects=False,
        )
        # Assert
        assert response.status_code in (403, 405)

    @pytest.mark.parametrize("endpoint", NOT_SERVED)
    def test_write_and_execution_endpoints_are_not_served(self, base_url, endpoint):
        # Arrange
        session = _anon()
        # Act
        response = session.get(
            _live(base_url, SHOWCASE, endpoint), allow_redirects=False
        )
        # Assert
        assert response.status_code == 404

    def test_private_live_paper_is_404(self, base_url):
        # Arrange
        _require_private()
        session = _anon()
        # Act
        response = session.get(_live(base_url, PRIVATE), allow_redirects=False)
        # Assert
        assert response.status_code == 404

    def test_private_claims_are_404(self, base_url):
        # Arrange
        _require_private()
        session = _anon()
        # Act
        response = session.get(
            _live(base_url, PRIVATE, "api/claims"), allow_redirects=False
        )
        # Assert
        assert response.status_code == 404

    def test_private_404_matches_a_missing_project(self, base_url):
        # Arrange
        _require_private()
        session = _anon()
        owner = PRIVATE.split("/", 1)[0]
        private = session.get(_live(base_url, PRIVATE, "api/claims"))
        # Act
        missing = session.get(
            _live(base_url, f"{owner}/no-such-project-e2e", "api/claims")
        )
        # Assert
        assert private.text == missing.text.replace(
            "no-such-project-e2e", PRIVATE.split("/", 1)[1]
        )


class TestSignedInNonMember:
    def test_showcase_claims_are_readable(
        self, base_url, authenticated_session, test_credentials
    ):
        # Arrange
        session = _member_free_session(authenticated_session, test_credentials)
        # Act
        response = session.get(_live(base_url, SHOWCASE, "api/claims"))
        # Assert
        assert response.status_code == 200

    def test_live_paper_shows_the_requested_project_not_their_own(
        self, base_url, authenticated_session, test_credentials
    ):
        # Arrange
        session = _member_free_session(authenticated_session, test_credentials)
        # Act
        body = session.get(_live(base_url, SHOWCASE)).text
        # Assert
        assert 'data-api-base="/apps/live-paper/api/"' in body

    def test_private_live_paper_is_404(
        self, base_url, authenticated_session, test_credentials
    ):
        # Arrange
        _require_private()
        session = _member_free_session(authenticated_session, test_credentials)
        # Act
        response = session.get(_live(base_url, PRIVATE), allow_redirects=False)
        # Assert
        assert response.status_code == 404

    def test_comment_post_is_refused(
        self, base_url, authenticated_session, test_credentials
    ):
        # Arrange
        session = _member_free_session(authenticated_session, test_credentials)
        # Act
        response = session.post(
            _live(base_url, SHOWCASE, "api/comments"),
            data=json.dumps({"comment": {"body": "probe"}}),
            headers={"Content-Type": "application/json"},
            allow_redirects=False,
        )
        # Assert
        assert response.status_code in (403, 405)
