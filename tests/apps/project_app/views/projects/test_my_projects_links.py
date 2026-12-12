#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The "My Projects" breadcrumb and Cancel on /new/ lead somewhere (UX audit M9).

They linked to /<username>/projects/, a route declared only in the shadowed
``project_app/urls.py`` module (the ``urls/`` package is what Django imports),
so the slug catch-all read "projects" as a project and answered 404. Every
link on the page that names the project list must answer 200.
"""

from __future__ import annotations

import re

import pytest
from django.contrib.auth.models import User

PASSWORD = "pw-1234567890"  # pragma: allowlist secret


@pytest.fixture
def signed_in(client):
    user = User.objects.create_user("m9-user", password=PASSWORD)
    client.force_login(user)
    return client


def _hrefs_before(html: str, label: str) -> list[str]:
    return re.findall(r'href="([^"]+)"[^>]*>\s*' + re.escape(label), html)


@pytest.mark.django_db
@pytest.mark.parametrize("label", ["My Projects", "Cancel"])
def test_project_list_links_on_new_page_answer_200(signed_in, label):
    # Arrange
    html = signed_in.get("/new/").content.decode()
    hrefs = _hrefs_before(html, label)
    # Act
    statuses = {href: signed_in.get(href).status_code for href in hrefs}
    # Assert
    assert hrefs and set(statuses.values()) == {200}, statuses


@pytest.mark.django_db
def test_no_link_targets_the_missing_projects_route(signed_in):
    # Arrange
    missing = 'href="/m9-user/projects/"'
    # Act
    html = signed_in.get("/new/").content.decode()
    # Assert
    assert missing not in html
