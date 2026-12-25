#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Every hub page carries exactly ONE Umami analytics script tag.

WHAT HAPPENED (prod usage report, 2026-12-04). Every page's HTML carried the
Umami ``<script data-website-id=...>`` twice: once from
``templates/global_base.html`` and once from
``templates/global_base_partials/global_head_meta.html``, which global_base
includes a few lines earlier. Two tags means the tracker loads twice and can
count each pageview twice. The single include now lives in global_base.html;
the head-meta partial carries none.

WHY RENDER PAGES INSTEAD OF GREPPING TEMPLATES. The duplicate was invisible in
either file alone: each held one well-formed tag. Only the rendered page shows
the sum of the base, its partials and whatever a leaf shell adds, so the test
counts tags in real responses for a representative set of pages: the public
landing page, signup, signed-in app pages, and a leaf page rendered through
the hub's shared app shell.

The tag is counted by PARSING (``<script>`` elements with a
``data-website-id`` attribute), not by substring, so a comment or prose that
mentions the attribute cannot satisfy or break the count.

No mocks -- real Django test client, real templates. One assertion per test
(STX-TQ007).
"""

from __future__ import annotations

from html.parser import HTMLParser

from django.contrib.auth.models import User
from django.template import engines
from django.test import RequestFactory, TestCase, override_settings

WEBSITE_ID = "00000000-test-umami-single-include"


class _UmamiTags(HTMLParser):
    """Collect the ``data-website-id`` of every Umami script element."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.website_ids: list[str] = []
        self.waits: list[bool] = []

    def handle_starttag(self, tag, attrs):
        if tag != "script":
            return
        attrs = dict(attrs)
        if "data-website-id" in attrs:
            self.website_ids.append(attrs["data-website-id"])
            # Without ``async`` the page's start waits for this server.
            self.waits.append("async" not in attrs or "defer" in attrs)


def _umami_ids(html: str) -> list[str]:
    parser = _UmamiTags()
    parser.feed(html)
    return parser.website_ids


@override_settings(UMAMI_WEBSITE_ID=WEBSITE_ID)
class UmamiScriptIncludedOnceTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="umami-single-include-user",
            password="TestPass123!",  # pragma: allowlist secret
        )

    def _get(self, url: str, signed_in: bool = False) -> list[str]:
        if signed_in:
            self.client.force_login(self.user)
        response = self.client.get(url)
        assert response.status_code == 200, (url, response.status_code)
        return _umami_ids(response.content.decode("utf-8"))

    def test_the_page_does_not_wait_for_the_counter(self):
        # Arrange
        parser = _UmamiTags()
        # Act
        parser.feed(self.client.get("/landing/").content.decode("utf-8"))
        # Assert
        assert parser.waits == [False]

    def test_public_landing_has_one_umami_tag(self):
        # Arrange
        url = "/landing/"
        # Act
        ids = self._get(url)
        # Assert
        assert ids == [WEBSITE_ID]

    def test_signup_has_one_umami_tag(self):
        # Arrange
        url = "/auth/signup/"
        # Act
        ids = self._get(url)
        # Assert
        assert ids == [WEBSITE_ID]

    def test_signed_in_app_launcher_has_one_umami_tag(self):
        # Arrange
        url = "/apps/"
        # Act
        ids = self._get(url, signed_in=True)
        # Assert
        assert ids == [WEBSITE_ID]

    def test_signed_in_my_projects_app_has_one_umami_tag(self):
        # Arrange
        url = "/apps/my-projects/"
        # Act
        ids = self._get(url, signed_in=True)
        # Assert
        assert ids == [WEBSITE_ID]

    def test_leaf_page_in_shared_app_shell_has_one_umami_tag(self):
        # Arrange: a mounted leaf app's page, as scitex-agent-container's
        # dashboards are written, rendered with the request so the context
        # processors (which carry the Umami settings) run.
        leaf = engines["django"].from_string(
            '{% extends "scitex_app/app_shell.html" %}'
            "{% block scitex_app_content %}LEAF{% endblock %}"
        )
        request = RequestFactory().get("/apps/agent-container/")
        request.user = self.user
        request.session = self.client.session
        # Act
        ids = _umami_ids(leaf.render(request=request))
        # Assert
        assert ids == [WEBSITE_ID]

    def test_analytics_opt_out_removes_the_umami_tag(self):
        # Arrange
        self.user.profile.analytics_opt_out = True
        self.user.profile.save()
        # Act
        ids = self._get("/apps/my-projects/", signed_in=True)
        # Assert
        assert ids == []
