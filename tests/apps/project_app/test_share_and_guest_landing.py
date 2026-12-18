#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sharing a project: the Share action, the guest-link length, the guest page.

Card: beta1215-share-button-missing (beta review 2026-12-15, rows 7, 8, 14).

- An owner sees a Share action on the project page and in the Writer and Live
  Paper headers; nobody else does. It opens Settings > Guests.
- A guest link made for N days stays valid for N days (it used to say 7).
- The guest landing page is on the SciTeX brand, names the project and the
  inviter (display name, never the e-mail), and offers one clear action.

No mocks. One assertion per test.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.utils import timezone

pytestmark = pytest.mark.django_db

SETTINGS_GUESTS = "/alice/seri-demo/settings/#guests"


def _user(username, *, guest=False, first="", last=""):
    from django.contrib.auth import get_user_model

    from apps.infra.accounts_app.models import UserProfile

    user = get_user_model().objects.create_user(
        username=username,
        password="pw-not-used",
        email=f"{username}@example.org",
        first_name=first,
        last_name=last,
    )
    if guest:
        UserProfile.objects.filter(user=user).update(
            account_type=UserProfile.ACCOUNT_GUEST
        )
    return get_user_model().objects.get(pk=user.pk)


def _client_for(user):
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def world():
    from apps.infra.project_app.models import Project

    alice = _user("alice", first="Alice", last="Owner")
    carol = _user("carol")
    demo = Project.objects.create(
        name="seri-demo",
        slug="seri-demo",
        owner=alice,
        visibility="private",
        description="",
        title="Sleep spindles study",
    )
    return {"alice": alice, "carol": carol, "demo": demo}


@pytest.fixture
def carol_collaborates(world):
    """carol is a permanent collaborator (not the owner) on alice's project."""
    from apps.infra.project_app.models import ProjectMembership

    ProjectMembership.objects.create(
        project=world["demo"], user=world["carol"], role="collaborator"
    )
    return world["carol"]


def _link_invite(world, days):
    from apps.infra.project_app.services import guest_access

    return guest_access.create_invite(
        world["demo"], world["alice"], email="", access_days=days
    )


# ---------------------------------------------------------------------------
# guest-link length honours the chosen days
# ---------------------------------------------------------------------------


class TestGuestLinkDays:
    @pytest.mark.parametrize("days", [1, 3, 30, 90])
    def test_link_stays_valid_for_the_chosen_days(self, world, days):
        # Arrange
        before = timezone.now()
        # Act
        invite, _raw = _link_invite(world, days)
        # Assert
        assert (
            before + timedelta(days=days)
            <= invite.link_expires_at
            <= timezone.now() + timedelta(days=days)
        )

    def test_settings_show_the_chosen_days_as_valid_until(self, world):
        # Arrange
        client = _client_for(world["alice"])
        client.post(
            "/alice/seri-demo/settings/guests/",
            {"action": "invite", "email": "", "role": "viewer", "access_days": "30"},
        )
        expected = (timezone.now() + timedelta(days=30)).strftime("%Y-%m-%d")
        # Act
        page = client.get("/alice/seri-demo/settings/").content.decode()
        # Assert
        assert f"link valid until {expected}" in " ".join(page.split())


# ---------------------------------------------------------------------------
# Share action on the project page
# ---------------------------------------------------------------------------


class TestProjectPageShare:
    def test_owner_sees_share_on_the_project_page(self, world):
        # Arrange
        client = _client_for(world["alice"])
        # Act
        page = client.get("/alice/seri-demo/").content.decode()
        # Assert
        assert f'data-project-share href="{SETTINGS_GUESTS}"' in page

    def test_collaborator_does_not_see_share(self, world, carol_collaborates):
        # Arrange
        client = _client_for(carol_collaborates)
        # Act
        page = client.get("/alice/seri-demo/").content.decode()
        # Assert
        assert "data-project-share" not in page

    def test_share_target_opens_the_guests_section(self, world):
        # Arrange
        client = _client_for(world["alice"])
        # Act
        page = client.get("/alice/seri-demo/settings/").content.decode()
        # Assert
        assert 'id="guests"' in page


# ---------------------------------------------------------------------------
# Share action in the Writer / Live Paper headers (hub-injected)
# ---------------------------------------------------------------------------

LEAF_PAGE = (
    "<html><head><title>Leaf</title></head>"
    '<body><div id="workspace-three-col"><div data-stx-app-header '
    'data-app-title="SciTeX Writer"></div></div></body></html>'
)


def _inject(user, path):
    from apps.infra.workspace_app.middleware_site_content_frame import (
        inject_frame_stylesheet,
    )

    request = RequestFactory().get(path)
    request.user = user
    request.session = {}
    response = HttpResponse(LEAF_PAGE, content_type="text/html; charset=utf-8")
    inject_frame_stylesheet(request, response)
    return response.content.decode()


class TestLeafHeaderShare:
    @pytest.mark.parametrize(
        "path",
        [
            "/apps/writer/?project=alice/seri-demo",
            "/apps/live-paper/?project=alice/seri-demo",
        ],
    )
    def test_owner_gets_share_url_on_writer_and_live_paper(self, world, path):
        # Arrange
        alice = world["alice"]
        # Act
        page = _inject(alice, path)
        # Assert
        assert f'data-stx-share-url="{SETTINGS_GUESTS}"' in page

    def test_collaborator_gets_no_share_url(self, world, carol_collaborates):
        # Arrange
        path = "/apps/writer/?project=alice/seri-demo"
        # Act
        page = _inject(carol_collaborates, path)
        # Assert
        assert "data-stx-share-url" not in page

    def test_anonymous_gets_no_share_url(self, world):
        # Arrange
        path = "/apps/live-paper/?project=alice/seri-demo"
        # Act
        page = _inject(AnonymousUser(), path)
        # Assert
        assert "data-stx-share-url" not in page

    def test_other_leaf_apps_get_no_share_url(self, world):
        # Arrange
        path = "/apps/scholar/?project=alice/seri-demo"
        # Act
        page = _inject(world["alice"], path)
        # Assert
        assert "data-stx-share-url" not in page


# ---------------------------------------------------------------------------
# the guest landing page
# ---------------------------------------------------------------------------


def _landing(raw):
    """The guest landing page as an anonymous visitor sees it."""
    return Client().get(f"/invitations/guest/{raw}/").content.decode()


class TestGuestLanding:
    @pytest.mark.parametrize(
        "expected",
        [
            "Sleep spindles study",  # names the project
            "Alice Owner",  # names the inviter by display name
            'class="guest-logo"',  # SciTeX logo
            "scitex_sdk/ui/css/primitives/colors.css",  # shared brand tokens
            'data-theme="dark"',  # navy brand theme
        ],
    )
    def test_landing_shows(self, world, expected):
        # Arrange
        _invite, raw = _link_invite(world, 30)
        # Act
        page = _landing(raw)
        # Assert
        assert expected in page

    def test_never_shows_the_inviter_email(self, world):
        # Arrange
        _invite, raw = _link_invite(world, 30)
        # Act
        page = _landing(raw)
        # Assert
        assert world["alice"].email not in page

    def test_offers_one_clear_action(self, world):
        # Arrange
        _invite, raw = _link_invite(world, 30)
        # Act
        page = _landing(raw)
        # Assert
        assert page.count('class="btn btn-primary"') == 1
