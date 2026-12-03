#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/security/test_published_papers.py
"""Papers a deployment publishes (``SCITEX_HUB_PUBLISHED_PAPERS``).

Requests go through the full URLconf and middleware stack (Django's test
client) with real bundles on disk:

* ``/papers/<alias>/`` and ``/papers/<alias>/<version>/`` redirect to the one
  Live Paper URL of the project the alias names; an unknown alias is a 404;
* a PUBLIC published project's Live Paper is readable by a signed-out
  visitor, through the existing read-only gate;
* an alias does not open a PRIVATE project: its Live Paper stays the
  missing-project 404;
* a published project exposes only the files it holds: any other path is a
  404 (the paper's private repository is a separate, private project).

One assertion per test (STX-TQ007).
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, override_settings

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.project_filesystem import (
    get_project_filesystem_manager,
)
from apps.infra.project_app.showcase import published_papers

pytest.importorskip("scitex_live_paper", reason="scitex-live-paper not installed")

pytestmark = [pytest.mark.security]

#: One owner per test process: parallel workers (pytest-xdist) each create
#: this owner's project directories on disk, so they must not share them.
OWNER = f"papers-owner-{os.getpid()}"
PUBLISHED = (
    f"paper={OWNER}/paper-latest, paper/v0.1={OWNER}/paper-v0-1, "
    f"hidden={OWNER}/paper-private"
)
CLAIM = {
    "claim_id": "n_runs",
    "file_path": "manuscript.tex",
    "claim_type": "value",
    "claim_value": "51",
    "status": "verified",
    "source_file": "data/summary.json",
    "source_hash": "sha256:abc123",
}


def _write_project(root: Path, claim_id: str) -> None:
    bundle = root / "data/live_paper/bundle"
    bundle.mkdir(parents=True)
    (bundle / "manuscript.tex").write_text(
        r"\documentclass{article}\begin{document}51 runs\end{document}"
    )
    (bundle / "claims.json").write_text(json.dumps([{**CLAIM, "claim_id": claim_id}]))
    (root / "data/summary.json").write_text('{"n": 51}')


@override_settings(
    ALLOWED_HOSTS=["testserver"],
    SCITEX_HUB_SHOWCASE_PROJECT="",
    SCITEX_HUB_PUBLISHED_PAPERS=PUBLISHED,
)
class PublishedPapersTest(TestCase):
    SLUGS = ("paper-latest", "paper-v0-1", "paper-private")

    @classmethod
    def tearDownClass(cls):
        for root in getattr(cls, "roots", []):
            shutil.rmtree(root, ignore_errors=True)
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        owner = User.objects.create_user(username=OWNER, password="x-owner-pw")
        # Where the hub keeps this owner's projects: the file pages and the
        # Live Paper resolver then read the same directory.
        base = Path(get_project_filesystem_manager(owner).base_path)
        cls.roots = []
        for slug, visibility, claim_id in zip(
            cls.SLUGS,
            ("public", "public", "private"),
            ("latest_claim", "pinned_claim", "private_claim"),
        ):
            root = base / slug
            shutil.rmtree(root, ignore_errors=True)
            _write_project(root, claim_id)
            cls.roots.append(root)
            Project.objects.create(
                owner=owner,
                name=slug,
                slug=slug,
                visibility=visibility,
                local_path=str(root),
            )

    def setUp(self):
        # Rate-limit counters live in the cache; start every test at zero.
        cache.clear()

    # ---- the alias -----------------------------------------------------------

    def test_alias_redirects_to_the_live_paper_url(self):
        # Arrange
        client = Client()
        # Act
        response = client.get("/papers/paper/")
        # Assert
        assert response["Location"] == (
            f"/apps/live-paper/?project={OWNER}/paper-latest"
        )

    def test_alias_redirect_is_temporary(self):
        # Arrange
        client = Client()
        # Act
        response = client.get("/papers/paper/")
        # Assert
        assert response.status_code == 302

    def test_versioned_alias_redirects_to_the_pinned_project(self):
        # Arrange
        client = Client()
        # Act
        response = client.get("/papers/paper/v0.1/")
        # Assert
        assert response["Location"] == f"/apps/live-paper/?project={OWNER}/paper-v0-1"

    def test_unknown_alias_is_404(self):
        # Arrange
        client = Client()
        # Act
        response = client.get("/papers/unknown/")
        # Assert
        assert response.status_code == 404

    def test_unknown_version_is_404(self):
        # Arrange
        client = Client()
        # Act
        response = client.get("/papers/paper/v9.9/")
        # Assert
        assert response.status_code == 404

    # ---- what the alias opens ------------------------------------------------

    def test_visitor_reads_published_public_paper(self):
        # Arrange
        client = Client()
        # Act
        response = client.get(
            "/apps/live-paper/api/claims", {"project": f"{OWNER}/paper-latest"}
        )
        # Assert
        assert [c["claim_id"] for c in response.json()["claims"]] == ["latest_claim"]

    def test_visitor_reads_pinned_version(self):
        # Arrange
        client = Client()
        # Act
        response = client.get(
            "/apps/live-paper/api/claims", {"project": f"{OWNER}/paper-v0-1"}
        )
        # Assert
        assert [c["claim_id"] for c in response.json()["claims"]] == ["pinned_claim"]

    def test_alias_does_not_open_a_private_project(self):
        # Arrange
        client = Client()
        # Act
        response = client.get(
            "/apps/live-paper/api/claims", {"project": f"{OWNER}/paper-private"}
        )
        # Assert
        assert response.status_code == 404

    def test_visitor_cannot_write_to_published_paper(self):
        # Arrange
        client = Client()
        # Act
        response = client.post(
            f"/apps/live-paper/api/comments?project={OWNER}/paper-latest",
            {"body": "x"},
        )
        # Assert
        assert response.status_code in (403, 405)

    def test_published_folder_opens_for_a_visitor(self):
        # Arrange (positive control for the 404 below)
        client = Client()
        # Act
        response = client.get(f"/{OWNER}/paper-latest/data/")
        # Assert
        assert response.status_code == 200

    def test_folder_outside_the_published_files_is_404(self):
        # Arrange
        client = Client()
        # Act
        response = client.get(f"/{OWNER}/paper-latest/data/cohort_b_heldout/")
        # Assert
        assert response.status_code == 404

    def test_published_file_opens_for_a_visitor(self):
        # Arrange (positive control for the 404 below)
        client = Client()
        # Act
        response = client.get(f"/{OWNER}/paper-latest/blob/data/summary.json")
        # Assert
        assert response.status_code == 200

    def test_path_outside_the_published_files_is_404(self):
        # Arrange
        client = Client()
        # Act
        response = client.get(
            f"/{OWNER}/paper-latest/blob/data/cohort_b_heldout/answers.json"
        )
        # Assert
        assert response.status_code == 404


@override_settings(
    SCITEX_HUB_PUBLISHED_PAPERS=(
        "good=me/one, Bad Alias=me/two, noequals, v=me/a/b, x/y/z=me/three, =me/four"
    )
)
class PublishedPapersSettingTest(SimpleTestCase):
    def test_malformed_entries_are_skipped(self):
        # Arrange
        expected = {"good": ("me", "one")}
        # Act
        papers = published_papers()
        # Assert
        assert papers == expected


# EOF
