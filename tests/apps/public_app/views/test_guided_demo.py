#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/apps/public_app/views/test_guided_demo.py
"""``/demo/`` shows the PUBLIC showcase project read-only, or falls back.

Through the real URLconf and middleware (Django test client) with a real
bundle on disk. One assertion per test (STX-TQ007).
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from apps.infra.project_app.models import Project

pytest.importorskip("scitex_live_paper", reason="scitex-live-paper not installed")

OWNER = "demo-showcase-owner"
TEMPLATES = Path(settings.BASE_DIR) / "apps/infra/public_app/templates"


def _write_project(root: Path, with_bundle: bool = True) -> None:
    (root / "data/raw").mkdir(parents=True)
    (root / "scripts").mkdir(parents=True)
    if not with_bundle:
        return
    bundle = root / "data/live_paper/bundle"
    (bundle / "figz").mkdir(parents=True)
    (bundle / "manuscript.tex").write_text(
        r"\documentclass{article}\begin{document}x\end{document}"
    )
    (bundle / "claims.json").write_text(json.dumps([]))
    (bundle / "figz/fig1.png").write_bytes(b"\x89PNG\r\n\x1a\n")


@override_settings(ALLOWED_HOSTS=["testserver"])
class GuidedDemoTest(TestCase):
    @classmethod
    def setUpClass(cls):
        # Before super(): TestCase.setUpClass runs setUpTestData, which uses it.
        cls.workdir = Path(tempfile.mkdtemp(prefix="guided-demo-"))
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.workdir, ignore_errors=True)
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        owner = User.objects.create_user(username=OWNER)
        for slug, visibility, with_bundle in (
            ("showcase", "public", True),
            ("secret", "private", True),
            ("empty", "public", False),
        ):
            root = cls.workdir / slug
            _write_project(root, with_bundle=with_bundle)
            Project.objects.create(
                owner=owner,
                name=slug.title(),
                slug=slug,
                visibility=visibility,
                local_path=str(root),
            )

    def setUp(self):
        # /demo/ is rate limited; its counters live in the cache.
        cache.clear()

    def _demo(self, project):
        with override_settings(SCITEX_HUB_SHOWCASE_PROJECT=project):
            return Client().get("/demo/")

    def test_public_showcase_renders_the_guided_demo(self):
        # Arrange
        project = f"{OWNER}/showcase"
        # Act
        response = self._demo(project)
        # Assert
        assert response.status_code == 200

    def test_guided_demo_embeds_the_read_only_live_paper(self):
        # Arrange
        project = f"{OWNER}/showcase"
        # Act
        body = self._demo(project).content.decode()
        # Assert
        assert f'src="/apps/live-paper/?project={OWNER}/showcase&amp;embed=1"' in body

    def test_guided_demo_links_the_data_folder(self):
        # Arrange
        project = f"{OWNER}/showcase"
        # Act
        body = self._demo(project).content.decode()
        # Assert
        assert f'href="/{OWNER}/showcase/data/raw/"' in body

    def test_guided_demo_shows_the_papers_figure(self):
        # Arrange
        project = f"{OWNER}/showcase"
        # Act
        body = self._demo(project).content.decode()
        # Assert
        assert (
            f"/{OWNER}/showcase/blob/data/live_paper/bundle/figz/fig1.png?mode=raw"
            in body
        )

    def test_guided_demo_offers_sign_up_as_the_next_step(self):
        # Arrange
        project = f"{OWNER}/showcase"
        # Act
        body = self._demo(project).content.decode()
        # Assert
        assert 'href="/auth/signup/"' in body

    def test_private_showcase_falls_back_to_the_demo_videos(self):
        # Arrange
        project = f"{OWNER}/secret"
        # Act
        response = self._demo(project)
        # Assert
        assert response["Location"] == "/demos/"

    def test_missing_showcase_falls_back_to_the_demo_videos(self):
        # Arrange
        project = f"{OWNER}/no-such-project"
        # Act
        response = self._demo(project)
        # Assert
        assert response["Location"] == "/demos/"

    def test_showcase_without_a_bundle_falls_back_to_the_demo_videos(self):
        # Arrange
        project = f"{OWNER}/empty"
        # Act
        response = self._demo(project)
        # Assert
        assert response["Location"] == "/demos/"

    def test_empty_setting_disables_the_guided_demo(self):
        # Arrange
        project = ""
        # Act
        response = self._demo(project)
        # Assert
        assert response["Location"] == "/demos/"

    def _landing(self, project):
        with override_settings(SCITEX_HUB_SHOWCASE_PROJECT=project):
            return Client().get("/landing/").content.decode()

    def test_landing_provenance_section_opens_the_guided_demo(self):
        # Arrange: the Clew section used to send visitors to an unpublished
        # paper project (404); it now shows the public showcase instead.
        project = f"{OWNER}/showcase"
        # Act
        body = self._landing(project)
        # Assert: the provenance section's button
        assert 'href="/demo/">See a finished paper verify itself' in body

    def test_without_a_showcase_the_landing_page_promises_no_paper(self):
        # Arrange
        project = f"{OWNER}/no-such-project"
        # Act
        body = self._landing(project)
        # Assert
        assert "verify itself" not in body

    def test_without_a_showcase_the_landing_button_leads_to_the_videos(self):
        # Arrange
        project = f"{OWNER}/no-such-project"
        # Act
        body = self._landing(project)
        # Assert
        assert 'href="/demos/">Watch the demo videos' in body

    def test_every_demo_button_takes_its_words_from_demo_link(self):
        # Arrange: a button with its own words would promise the paper always.
        address = "{% url 'public_app:demo' %}"
        # Act
        pages = [p.name for p in TEMPLATES.rglob("*.html") if address in p.read_text()]
        # Assert
        assert pages == []

    def test_landing_no_longer_links_the_unpublished_paper_project(self):
        # Arrange
        client = Client()
        # Act
        body = client.get("/landing/").content.decode()
        # Assert
        assert "paper-scitex-clew" not in body

    def test_landing_hero_leaves_the_guided_demo_to_the_modules(self):
        # Arrange: operator 2026-12-17 -- the hero holds only "Start free" and
        # "Log in"; the demo stays reachable from the provenance section.
        client = Client()
        # Act
        body = client.get("/landing/").content.decode()
        hero = body.split('class="landing-v2-hero"', 1)[-1].split("</section>", 1)[0]
        # Assert
        assert 'href="/demo/"' not in hero

if __name__ == "__main__":
    import os

    pytest.main([os.path.abspath(__file__)])
