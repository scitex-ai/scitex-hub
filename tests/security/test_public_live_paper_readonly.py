#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/security/test_public_live_paper_readonly.py
"""The read-only Live Paper at ``/<owner>/<slug>/live/``.

Requests go through the full URLconf and middleware stack (Django's test
client), with a real bundle on disk, so these tests pin what a browser gets:

* the flagged PUBLIC showcase's Live Paper is readable signed out and by a
  signed-in stranger;
* a public project that is NOT the flagged showcase answers 404 to
  non-members, like a missing project; its owner still reads it;
* signed-out requests are rate limited per IP by the existing anonymous tier;
* a PRIVATE project answers 404 to both, exactly like a project that does
  not exist (no existence leak); its members still read it;
* the route is read-only for everyone: writes answer 405 and endpoints that
  write, re-verify or reach beyond the bundle answer 404;
* the bundle comes from the project record, never from ``?working_dir=``,
  and a symlinked bundle member is refused.

One assertion per test (STX-TQ007).
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from apps.infra.project_app.models import Project, ProjectMembership

pytest.importorskip("scitex_live_paper", reason="scitex-live-paper not installed")

pytestmark = [pytest.mark.security]

OWNER = "lp-public-owner"
CLAIMS = [
    {
        "claim_id": "svc_accuracy",
        "file_path": "manuscript.tex",
        "claim_type": "value",
        "claim_value": "0.98",
        "status": "verified",
        "source_file": "scripts/mnist/02_train_classifiers_out/metrics.json",
        "source_hash": "sha256:abc123",
    }
]


#: A figure claim: the leaf's figure port serves ``figz/<figure_id>`` for it.
FIGURE_CLAIM = {
    "claim_id": "fig1_confusion",
    "file_path": "manuscript.tex",
    "claim_type": "figure",
    "status": "verified",
    "source_file": "scripts/plot_out/fig1.png",
    "source_hash": "sha256:def456",
    "figure_id": "fig1",
}
PNG = b"\x89PNG\r\n\x1a\n"


_CSRF_VALUE = re.compile(rb'(csrfmiddlewaretoken" value=")[^"]+')
#: Time-based static cache-buster (``?v=<unix seconds>``): two requests that
#: straddle a second boundary differ here.
_CACHE_BUSTER = re.compile(rb"\?v=\d+")


def _normalized_404(body: bytes, slug: str) -> bytes:
    """404 body without per-request noise.

    Removed: the CSRF token, the time-based cache-buster and the asked-for slug
    echoed back. Everything else must be byte-identical.
    """
    body = _CSRF_VALUE.sub(rb"\1<csrf>", body)
    body = _CACHE_BUSTER.sub(b"?v=<t>", body)
    return body.replace(f"/{slug}/".encode(), b"/<slug>/")


def _write_bundle(root: Path, claim_id: str = "svc_accuracy") -> Path:
    bundle = root / "data/live_paper/bundle"
    bundle.mkdir(parents=True)
    (bundle / "manuscript.tex").write_text(
        r"\documentclass{article}\begin{document}Accuracy 0.98\end{document}"
    )
    (bundle / "claims.json").write_text(
        json.dumps([{**CLAIMS[0], "claim_id": claim_id}, FIGURE_CLAIM])
    )
    (bundle / "figz").mkdir()
    (bundle / "figz/fig1.png").write_bytes(PNG)
    (bundle / "dag.mmd").write_text("graph TD\n  data --> svc_accuracy\n")
    return bundle


def _visits_allowed() -> int:
    from apps.workspace.scholar_app.middleware.rate_limit import ENDPOINT_LIMITS

    return ENDPOINT_LIMITS["public_live_paper"]["requests"]


@override_settings(
    ALLOWED_HOSTS=["testserver"], SCITEX_HUB_SHOWCASE_PROJECT=f"{OWNER}/showcase"
)
class PublicLivePaperTest(TestCase):
    @classmethod
    def setUpClass(cls):
        # Before super(): TestCase.setUpClass runs setUpTestData, which uses it.
        cls.workdir = Path(tempfile.mkdtemp(prefix="lp-public-"))
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.workdir, ignore_errors=True)
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username=OWNER, password="x-owner-pw")
        cls.stranger = User.objects.create_user(
            username="lp-stranger", password="x-stranger-pw"
        )
        cls.member = User.objects.create_user(
            username="lp-member", password="x-member-pw"
        )
        cls.public_root = cls.workdir / "public"
        cls.private_root = cls.workdir / "private"
        _write_bundle(cls.public_root)
        _write_bundle(cls.private_root, claim_id="private_only")
        cls.public = Project.objects.create(
            owner=cls.owner,
            name="Showcase",
            slug="showcase",
            visibility="public",
            local_path=str(cls.public_root),
        )
        cls.private = Project.objects.create(
            owner=cls.owner,
            name="Secret",
            slug="secret",
            visibility="private",
            local_path=str(cls.private_root),
        )
        ProjectMembership.objects.create(project=cls.private, user=cls.member)
        cls.unflagged_root = cls.workdir / "unflagged"
        _write_bundle(cls.unflagged_root, claim_id="unflagged_only")
        cls.unflagged = Project.objects.create(
            owner=cls.owner,
            name="public-not-showcase",
            slug="unflagged",
            visibility="public",
            local_path=str(cls.unflagged_root),
        )

    def setUp(self):
        # Rate-limit counters live in the cache; start every test at zero.
        cache.clear()

    def _as(self, user=None):
        client = Client()
        if user is not None:
            client.force_login(user)
        return client

    # ---- public project: readable by anyone -------------------------------

    def test_signed_out_visitor_opens_public_live_paper(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/showcase")
        # Assert
        assert response.status_code == 200

    def test_old_live_url_moves_permanently_to_the_app(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/?embed=1")
        # Assert
        assert (response.status_code, response["Location"]) == (
            301,
            f"/apps/live-paper/?project={OWNER}/showcase&embed=1",
        )

    def test_signed_out_visitor_reads_public_claims_with_hashes(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/claims")
        # Assert
        assert response.json()["claims"][0]["source_hash"] == "sha256:abc123"

    def test_signed_out_visitor_reads_public_dag(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/dag")
        # Assert
        assert "svc_accuracy" in response.json()["mermaid"]

    def test_signed_out_visitor_reads_public_claim_supports(self):
        # Arrange: what each sentence claim rests on (scitex-live-paper 0.5.40+).
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/claim-supports")
        # Assert
        assert (response.status_code, "supports" in response.json()) == (200, True)

    def test_signed_in_stranger_reads_public_claims(self):
        # Arrange
        client = self._as(self.stranger)
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/claims")
        # Assert
        assert response.status_code == 200

    def test_viewer_points_its_api_at_the_app(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/showcase")
        # Assert
        assert 'data-api-base="/apps/live-paper/api/"' in response.content.decode()

    # ---- private project: 404 to non-members, like a missing project -----

    def test_signed_out_visitor_is_sent_to_sign_in_for_private_live_paper(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/secret")
        # Assert: sign in, then back to this very page.
        assert (response.status_code, response["Location"]) == (
            302,
            f"/auth/login/?next=/apps/live-paper/%3Fproject%3D{OWNER}/secret",
        )

    def test_signed_out_visitor_is_sent_to_sign_in_for_a_missing_project(self):
        # Arrange: the same answer as for a private project, so it reveals
        # nothing about which projects exist.
        client = self._as()
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/no-such")
        # Assert
        assert (response.status_code, response["Location"]) == (
            302,
            f"/auth/login/?next=/apps/live-paper/%3Fproject%3D{OWNER}/no-such",
        )

    def test_signed_in_stranger_reads_a_plain_message_for_private_live_paper(self):
        # Arrange
        client = self._as(self.stranger)
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/secret")
        # Assert: a 404 page with the message and a way home, not an error dump.
        body = response.content.decode()
        assert (
            response.status_code,
            "your account can&#x27;t open it" in body,
            'href="/"' in body,
            "Project not found" in body,
        ) == (404, True, True, False)

    def test_signed_in_stranger_reads_the_same_page_for_a_missing_project(self):
        # Arrange
        private = self._as(self.stranger).get(
            f"/apps/live-paper/?project={OWNER}/secret"
        )
        # Act
        missing = self._as(self.stranger).get(
            f"/apps/live-paper/?project={OWNER}/no-such"
        )
        # Assert: identical but for the asked-for slug, echoed in the URL
        # (``?project=<owner>/<slug>``, e.g. the sign-in "next" field).
        assert _normalized_404(private.content, "secret").replace(
            b"secret", b"<slug>"
        ) == _normalized_404(missing.content, "no-such").replace(b"no-such", b"<slug>")

    def test_owner_opens_private_live_paper(self):
        # Arrange
        client = self._as(self.owner)
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/secret")
        # Assert
        assert response.status_code == 200

    def test_signed_out_visitor_gets_404_for_private_claims(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/secret/live/api/claims")
        # Assert
        assert response.status_code == 404

    def test_signed_in_stranger_gets_404_for_private_live_paper(self):
        # Arrange
        client = self._as(self.stranger)
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/secret")
        # Assert
        assert response.status_code == 404

    def test_signed_in_stranger_gets_404_for_private_claims(self):
        # Arrange
        client = self._as(self.stranger)
        # Act
        response = client.get(f"/{OWNER}/secret/live/api/claims")
        # Assert
        assert response.status_code == 404

    def test_private_404_body_matches_a_missing_project(self):
        # Arrange: the only differences allowed are the per-request CSRF token
        # and the requested slug echoed back (e.g. in the sign-in "next" field).
        # Anything else (a title, a name, a menu) would tell a stranger the
        # private project exists.
        private = self._as(self.stranger).get(f"/{OWNER}/secret/live/api/claims")
        # Act
        missing = self._as(self.stranger).get(f"/{OWNER}/no-such/live/api/claims")
        # Assert
        assert _normalized_404(private.content, "secret") == _normalized_404(
            missing.content, "no-such"
        )

    def test_member_reads_private_live_paper(self):
        # Arrange
        client = self._as(self.member)
        # Act
        response = client.get(f"/{OWNER}/secret/live/api/claims")
        # Assert
        assert response.status_code == 200

    # ---- public but not the flagged showcase: members only ----------------

    def test_signed_out_visitor_gets_404_for_unflagged_public_project(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/unflagged/live/api/claims")
        # Assert
        assert response.status_code == 404

    def test_signed_in_stranger_gets_404_for_unflagged_public_project(self):
        # Arrange
        client = self._as(self.stranger)
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/unflagged")
        # Assert
        assert response.status_code == 404

    def test_owner_reads_unflagged_public_project(self):
        # Arrange
        client = self._as(self.owner)
        # Act
        response = client.get(f"/{OWNER}/unflagged/live/api/claims")
        # Assert
        assert response.status_code == 200

    @override_settings(SCITEX_HUB_SHOWCASE_PROJECT="")
    def test_empty_setting_flags_no_showcase(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/claims")
        # Assert
        assert response.status_code == 404

    # ---- rate limited: per IP, with room for a class behind one address ----

    def test_thirty_visitors_of_one_address_open_the_paper_in_a_minute(self):
        # Arrange: one opening of the paper is ten requests
        client = self._as()
        # Act
        codes = {
            client.get(f"/{OWNER}/showcase/live/api/ping").status_code
            for _ in range(30 * 10)
        }
        # Assert
        assert codes == {200}

    def test_refused_visitor_reads_when_to_try_again(self):
        # Arrange
        client = self._as()
        for _ in range(_visits_allowed()):
            client.get(f"/{OWNER}/showcase/live/api/ping")
        # Act
        page = client.get(f"/{OWNER}/showcase/live/api/ping", HTTP_ACCEPT="text/html")
        # Assert
        assert (
            page.status_code,
            1 <= int(page["Retry-After"]) <= 61,
            f"try again in {page['Retry-After']} seconds" in page.content.decode(),
        ) == (429, True, True)

    def test_signed_out_visitor_is_rate_limited_per_ip(self):
        # Arrange
        client = self._as()
        for _ in range(_visits_allowed()):
            client.get(f"/{OWNER}/showcase/live/api/ping")
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/ping")
        # Assert
        assert response.status_code == 429

    def test_rate_limit_is_per_ip(self):
        # Arrange
        client = self._as()
        for _ in range(_visits_allowed()):
            client.get(f"/{OWNER}/showcase/live/api/ping", REMOTE_ADDR="10.0.0.1")
        # Act
        response = client.get(
            f"/{OWNER}/showcase/live/api/ping", REMOTE_ADDR="10.0.0.2"
        )
        # Assert
        assert response.status_code == 200

    # ---- read-only for everyone -------------------------------------------

    def test_post_comment_is_refused_for_visitor(self):
        # Arrange
        client = self._as()
        # Act
        response = client.post(
            f"/{OWNER}/showcase/live/api/comments",
            data=json.dumps({"comment": {"body": "x"}}),
            content_type="application/json",
        )
        # Assert
        assert response.status_code == 405

    def test_post_comment_is_refused_for_owner(self):
        # Arrange
        client = self._as(self.owner)
        # Act
        response = client.post(
            f"/{OWNER}/showcase/live/api/comments",
            data=json.dumps({"comment": {"body": "x"}}),
            content_type="application/json",
        )
        # Assert
        assert response.status_code == 405

    def test_post_event_log_is_refused(self):
        # Arrange
        client = self._as()
        # Act
        response = client.post(
            f"/{OWNER}/showcase/live/api/event-log",
            data="{}",
            content_type="application/json",
        )
        # Assert
        assert response.status_code == 405

    def test_put_on_viewer_is_refused(self):
        # Arrange
        client = self._as()
        # Act
        response = client.put(f"/{OWNER}/showcase/live/")
        # Assert
        assert response.status_code == 405

    def test_no_file_was_written_by_refused_writes(self):
        # Arrange
        client = self._as()
        bundle = self.public_root / "data/live_paper/bundle"
        # Act
        client.post(
            f"/{OWNER}/showcase/live/api/comments",
            data=json.dumps({"comment": {"body": "x"}}),
            content_type="application/json",
        )
        client.post(
            f"/{OWNER}/showcase/live/api/event-log",
            data="{}",
            content_type="application/json",
        )
        # Assert
        assert sorted(p.name for p in bundle.iterdir()) == [
            "claims.json",
            "dag.mmd",
            "figz",
            "manuscript.tex",
        ]

    def test_comments_listing_is_empty_and_read_only(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/comments")
        # Assert
        assert (response.status_code, response.json()["comments"]) == (200, [])

    def test_reverify_is_not_served(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/claim/verify")
        # Assert
        assert response.status_code == 404

    def test_bulk_reverify_is_not_served(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/claims/verify")
        # Assert
        assert response.status_code == 404

    def test_host_port_adapters_are_not_served(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/port/snippet/x")
        # Assert
        assert response.status_code == 404

    # ---- figures: the figure port reads the bundle's own figz/ -----------

    def test_signed_out_visitor_opens_a_showcase_figure(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/port/figure/fig1")
        # Assert
        assert response.status_code == 200

    def test_showcase_figure_carries_its_figure_id(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/showcase/live/api/port/figure/fig1")
        # Assert
        assert response.json()["figure_id"] == "fig1"

    def test_signed_out_visitor_gets_404_for_a_private_figure(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/{OWNER}/secret/live/api/port/figure/fig1")
        # Assert
        assert response.status_code == 404

    def test_symlinked_figure_outside_the_project_is_refused(self):
        # Arrange: as the owner, so only the symlink rule can refuse it.
        outside = self.workdir / "outside-figure.png"
        outside.write_bytes(PNG)
        root = self.workdir / "linked-figure"
        bundle = _write_bundle(root)
        (bundle / "figz/fig1.png").unlink()
        (bundle / "figz/fig1.png").symlink_to(outside)
        Project.objects.create(
            owner=self.owner,
            name="linked-figure",
            slug="linked-figure",
            visibility="public",
            local_path=str(root),
        )
        # Act
        response = self._as(self.owner).get(
            f"/{OWNER}/linked-figure/live/api/port/figure/fig1"
        )
        # Assert
        assert response.status_code == 404

    # ---- the bundle comes from the project, nothing else ------------------

    def test_working_dir_from_the_request_is_ignored(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(
            f"/{OWNER}/showcase/live/api/claims",
            {"working_dir": str(self.private_root / "data/live_paper/bundle")},
        )
        # Assert
        assert response.json()["claims"][0]["claim_id"] == "svc_accuracy"

    def test_symlinked_claims_outside_the_project_are_refused(self):
        # Arrange
        outside = self.workdir / "outside-claims.json"
        outside.write_text(json.dumps([{**CLAIMS[0], "claim_id": "stolen"}]))
        root = self.workdir / "linked"
        bundle = _write_bundle(root)
        (bundle / "claims.json").unlink()
        (bundle / "claims.json").symlink_to(outside)
        Project.objects.create(
            owner=self.owner,
            name="Linked",
            slug="linked",
            visibility="public",
            local_path=str(root),
        )
        # Act: as the owner, who passes the access gate, so only the
        # symlink rule can refuse it.
        response = self._as(self.owner).get(f"/{OWNER}/linked/live/api/claims")
        # Assert
        assert response.status_code == 403

    # ---- one URL: /apps/live-paper/?project=<owner>/<slug> -----------------

    def test_signed_out_visitor_reads_showcase_claims_in_the_app(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(
            "/apps/live-paper/api/claims", {"project": f"{OWNER}/showcase"}
        )
        # Assert
        assert response.json()["claims"][0]["source_hash"] == "sha256:abc123"

    def test_app_comments_are_an_empty_read_only_list_for_visitors(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(
            "/apps/live-paper/api/comments", {"project": f"{OWNER}/showcase"}
        )
        # Assert
        assert (response.status_code, response.json()["count"]) == (200, 0)

    def test_app_refuses_a_visitor_comment(self):
        # Arrange
        client = self._as()
        # Act
        response = client.post(
            f"/apps/live-paper/api/comments?project={OWNER}/showcase",
            data=json.dumps({"comment": {"body": "x"}}),
            content_type="application/json",
        )
        # Assert
        assert response.status_code == 405

    def test_app_without_a_project_still_asks_visitors_to_sign_in(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get("/apps/live-paper/")
        # Assert
        assert (response.status_code, "/login" in response["Location"]) == (302, True)

    def test_member_is_sent_to_the_full_app(self):
        # Arrange
        from django.test import RequestFactory

        from apps.workspace.live_paper_app.public import read_only_target

        request = RequestFactory().get(
            "/apps/live-paper/api/claims", {"project": f"{OWNER}/secret"}
        )
        request.user = self.member
        # Act
        target = read_only_target(request)
        # Assert
        assert target is None

    def test_stranger_is_sent_to_the_read_only_gate(self):
        # Arrange
        from django.test import RequestFactory

        from apps.workspace.live_paper_app.public import read_only_target

        request = RequestFactory().get(
            "/apps/live-paper/api/claims", {"project": f"{OWNER}/secret"}
        )
        request.user = self.stranger
        # Act
        target = read_only_target(request)
        # Assert
        assert target == (OWNER, "secret")

    def test_app_names_the_viewed_project_in_the_picker(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/showcase")
        # Assert
        assert f'data-view-project="{OWNER}/showcase"' in response.content.decode()

    def test_app_title_names_the_viewed_project(self):
        # Arrange
        client = self._as()
        # Act
        response = client.get(f"/apps/live-paper/?project={OWNER}/showcase")
        # Assert
        assert re.search(r"<title>\s*Showcase\b", response.content.decode()) is not None


if __name__ == "__main__":
    import os

    pytest.main([os.path.abspath(__file__)])
