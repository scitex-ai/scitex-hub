#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Guest access: one project, expiring, revocable, least authority.

Card: hub-guest-access-20261212. Design in
apps/infra/project_app/services/guest_access.py.

The attacker-role self-review is written down as tests here, one class per
attack: cross-project access by guessing, API endpoints that bypass the views,
file/compute/terminal surfaces, Gitea, invite-token replay and guessing,
expired-guest sessions, and privilege escalation by editing one's own role.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.test import Client, RequestFactory
from django.utils import timezone

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# helpers and fixtures
# ---------------------------------------------------------------------------


def _user(username, *, guest=False, email=None):
    from django.contrib.auth import get_user_model

    from apps.infra.accounts_app.models import UserProfile

    user = get_user_model().objects.create_user(
        username=username,
        password="pw-not-used",
        email=email or f"{username}@example.org",
    )
    if guest:
        UserProfile.objects.filter(user=user).update(
            account_type=UserProfile.ACCOUNT_GUEST
        )
    # A fresh instance: the signal cached a profile object on the old one.
    return get_user_model().objects.get(pk=user.pk)


def _project(owner, slug):
    from apps.infra.project_app.models import Project

    return Project.objects.create(
        name=slug, slug=slug, owner=owner, visibility="private", description=""
    )


def _client_for(user):
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def world():
    alice = _user("alice")  # the owner
    carol = _user("carol")  # another owner
    bob = _user("bob", guest=True)  # the guest
    return {
        "alice": alice,
        "carol": carol,
        "bob": bob,
        "demo": _project(alice, "seri-demo"),
        "unshared": _project(alice, "unshared"),
        "secret": _project(carol, "secret"),
    }


def _invite(world, *, role="viewer", email="bob@example.org", days=30):
    from apps.infra.project_app.services import guest_access

    return guest_access.create_invite(
        world["demo"], world["alice"], email=email, role=role, access_days=days
    )


@pytest.fixture
def pending(world):
    """A pending email invite to bob: (invite, raw_token)."""
    return _invite(world)


@pytest.fixture
def accepted(world, pending):
    """bob accepted a viewer invite: (invite, raw_token, membership)."""
    from apps.infra.project_app.services import guest_access

    invite, raw = pending
    return invite, raw, guest_access.accept_invite(invite, world["bob"])


@pytest.fixture
def accepted_editor(world):
    from apps.infra.project_app.services import guest_access

    invite, raw = _invite(world, role="editor")
    return invite, raw, guest_access.accept_invite(invite, world["bob"])


@pytest.fixture
def bob_client(world):
    return _client_for(world["bob"])


def _decide(user, method, path):
    from apps.infra.project_app.services.guest_access import guest_request_decision

    request = getattr(RequestFactory(), method)(path)
    request.user = user
    return guest_request_decision(request)


# ---------------------------------------------------------------------------
# invite lifecycle
# ---------------------------------------------------------------------------


class TestInviteCreation:
    def test_the_raw_token_is_not_stored(self, pending):
        # Arrange
        from apps.infra.project_app.models import GuestInvite

        invite, raw = pending
        # Act
        stored = GuestInvite.objects.get(pk=invite.pk)
        # Assert
        assert raw not in (stored.token_hash, stored.email)

    def test_the_token_finds_its_invite_by_digest(self, pending):
        # Arrange
        from apps.infra.project_app.services import guest_access

        invite, raw = pending
        # Act
        found = guest_access.find_invite(raw)
        # Assert
        assert found.pk == invite.pk

    def test_a_near_miss_token_finds_nothing(self, pending):
        # Arrange
        from apps.infra.project_app.services import guest_access

        _, raw = pending
        # Act
        found = guest_access.find_invite(raw + "x")
        # Assert
        assert found is None

    @pytest.mark.parametrize("who", ["carol", "bob"])
    def test_only_the_owner_can_invite(self, world, who):
        # Arrange
        from apps.infra.project_app.services import guest_access

        # Act / Assert via raises
        # Act
        call = lambda: guest_access.create_invite(  # noqa: E731
            world["demo"], world[who], role="viewer"
        )
        # Assert
        with pytest.raises(guest_access.GuestAccessError):
            call()

    def test_access_length_defaults_to_30_days(self, world):
        # Arrange
        from apps.infra.project_app.services import guest_access

        # Act
        invite, _ = guest_access.create_invite(world["demo"], world["alice"])
        # Assert
        assert invite.access_days == 30

    @pytest.mark.parametrize("days", [0, 366, "x"])
    def test_access_length_is_bounded(self, world, days):
        # Arrange
        from apps.infra.project_app.services import guest_access

        # Act
        call = lambda: guest_access.create_invite(  # noqa: E731
            world["demo"], world["alice"], access_days=days
        )
        # Assert
        with pytest.raises(guest_access.GuestAccessError):
            call()


    def test_pending_invites_per_project_are_capped(self, world):
        # Arrange
        from apps.infra.project_app.services import guest_access
        from apps.infra.project_app.services.guest_access._lifecycle import (
            MAX_PENDING_INVITES_PER_PROJECT,
        )

        for i in range(MAX_PENDING_INVITES_PER_PROJECT):
            guest_access.create_invite(
                world["demo"], world["alice"], email=f"p{i}@example.org"
            )
        # Act
        call = lambda: guest_access.create_invite(  # noqa: E731
            world["demo"], world["alice"], email="one-more@example.org"
        )
        # Assert
        with pytest.raises(guest_access.GuestAccessError):
            call()


class TestInviteReview:
    def test_opening_the_link_shows_a_review(self, pending, bob_client):
        # Arrange
        _, raw = pending
        # Act
        response = bob_client.get(f"/invitations/guest/{raw}/")
        # Assert
        assert b'data-guest-invite-state="review"' in response.content

    def test_opening_the_link_joins_nothing(self, world, pending, bob_client):
        # Arrange
        from apps.infra.project_app.models import ProjectMembership

        _, raw = pending
        # Act
        bob_client.get(f"/invitations/guest/{raw}/")
        # Assert
        assert not ProjectMembership.objects.filter(user=world["bob"]).exists()

    @pytest.mark.parametrize(
        "header,value",
        [
            ("Cache-Control", "no-store"),
            ("Referrer-Policy", "same-origin"),
            ("X-Robots-Tag", "noindex, nofollow"),
        ],
    )
    def test_the_invite_page_does_not_leak_its_token(
        self, pending, bob_client, header, value
    ):
        # Arrange
        _, raw = pending
        # Act
        response = bob_client.get(f"/invitations/guest/{raw}/")
        # Assert
        assert response.headers[header] == value

    @pytest.mark.parametrize("leak", [b"seri-demo", b"alice"])
    def test_an_anonymous_visitor_learns_nothing_about_the_project(self, pending, leak):
        # Arrange
        _, raw = pending
        # Act
        response = Client().get(f"/invitations/guest/{raw}/")
        # Assert
        assert leak not in response.content


class TestInviteAcceptance:
    def test_posting_accept_creates_a_read_only_membership(
        self, world, pending, bob_client
    ):
        # Arrange
        from apps.infra.project_app.models import ProjectMembership

        _, raw = pending
        # Act
        bob_client.post(f"/invitations/guest/{raw}/")
        # Assert
        assert (
            ProjectMembership.objects.get(
                user=world["bob"], project=world["demo"]
            ).permission_level
            == "read"
        )

    def test_accepted_access_ends_after_30_days(self, accepted):
        # Arrange
        _, _, membership = accepted
        # Act
        remaining = membership.expires_at - timezone.now()
        # Assert
        assert timedelta(days=29) < remaining <= timedelta(days=30)

    def test_accepting_lands_in_the_project(self, pending, bob_client):
        # Arrange
        _, raw = pending
        # Act
        response = bob_client.post(f"/invitations/guest/{raw}/")
        # Assert
        assert response.headers["Location"] == "/alice/seri-demo/"


class TestGuestSignup:
    def test_signup_from_an_invite_starts_the_normal_signup(self, world):
        # Arrange
        _, raw = _invite(world, email="newcomer@example.org")
        # Act
        response = Client().get(f"/invitations/guest/{raw}/signup/")
        # Assert
        assert response.headers["Location"].startswith("/auth/signup/")

    def test_the_new_account_is_marked_guest_before_verification(self, world):
        # Arrange
        from apps.infra.accounts_app.models import UserProfile

        _, raw = _invite(world, email="newcomer@example.org")
        client = Client()
        client.get(f"/invitations/guest/{raw}/signup/")
        # Act
        client.post(
            "/auth/signup/",
            {
                "username": "newcomer",
                "email": "newcomer@example.org",
                "password": "Long-enough-passphrase-42",
                "agree_terms": "on",
            },
        )
        # Assert
        assert (
            UserProfile.objects.get(user__username="newcomer").account_type
            == UserProfile.ACCOUNT_GUEST
        )


class TestOwnerSettings:
    @pytest.fixture
    def owner_after_link_invite(self, world, accepted):
        client = _client_for(world["alice"])
        client.post(
            "/alice/seri-demo/settings/guests/",
            {"action": "invite", "email": "", "role": "editor", "access_days": "14"},
        )
        return client

    @pytest.mark.parametrize(
        "marker",
        [
            b'data-guest-settings="true"',
            b'data-guest-new-link="true"',
            b'data-guest-revoke="',
        ],
    )
    def test_settings_show_invite_form_new_link_and_revoke(
        self, owner_after_link_invite, marker
    ):
        # Arrange
        client = owner_after_link_invite
        # Act
        page = client.get("/alice/seri-demo/settings/")
        # Assert
        assert marker in page.content

    def test_the_new_link_is_shown_only_once(self, owner_after_link_invite):
        # Arrange
        client = owner_after_link_invite
        client.get("/alice/seri-demo/settings/")
        # Act
        again = client.get("/alice/seri-demo/settings/")
        # Assert
        assert b'data-guest-new-link="true"' not in again.content


class TestRevocation:
    def test_revoking_removes_the_membership(self, world, accepted):
        # Arrange
        from apps.infra.project_app.models import ProjectMembership
        from apps.infra.project_app.services import guest_access

        invite, _, _ = accepted
        # Act
        guest_access.revoke_invite(invite, world["alice"])
        # Assert
        assert not ProjectMembership.objects.filter(user=world["bob"]).exists()

    def test_an_open_session_is_refused_right_after_revocation(
        self, world, accepted, bob_client
    ):
        # Arrange
        from apps.infra.project_app.services import guest_access

        invite, _, _ = accepted
        bob_client.get("/invitations/guest/")
        guest_access.revoke_invite(invite, world["alice"])
        # Act
        response = bob_client.get("/alice/seri-demo/")
        # Assert
        assert response.status_code == 403


class TestGuestHome:
    @pytest.mark.parametrize(
        "marker", [b'data-guest-project="seri-demo"', b'data-guest-action="upgrade"']
    )
    def test_home_lists_the_project_and_offers_an_upgrade(
        self, accepted, bob_client, marker
    ):
        # Arrange
        path = "/invitations/guest/"
        # Act
        response = bob_client.get(path)
        # Assert
        assert marker in response.content

    def test_a_guest_can_upgrade_to_a_full_account(self, world, bob_client):
        # Arrange
        from apps.infra.accounts_app.models import UserProfile

        # Act
        bob_client.post("/invitations/guest/upgrade/")
        # Assert
        assert (
            UserProfile.objects.get(user=world["bob"]).account_type
            == UserProfile.ACCOUNT_FULL
        )


# ---------------------------------------------------------------------------
# attacker role: invite-token replay and guessing
# ---------------------------------------------------------------------------


class TestTokenAttacks:
    @pytest.mark.parametrize("who", ["bob", "dave"])
    def test_a_used_token_cannot_be_replayed(self, world, accepted, who):
        # Arrange
        _, raw, _ = accepted
        world["dave"] = _user("dave", guest=True)
        # Act
        response = _client_for(world[who]).post(f"/invitations/guest/{raw}/")
        # Assert
        assert response.status_code == 404

    def test_a_replay_attempt_is_audited(self, world, accepted, bob_client):
        # Arrange
        from apps.infra.project_app.models import GuestAccessEvent

        _, raw, _ = accepted
        # Act
        bob_client.post(f"/invitations/guest/{raw}/")
        # Assert
        assert GuestAccessEvent.objects.filter(
            user=world["bob"], action="invite_invalid"
        ).exists()

    def test_the_audit_log_never_stores_a_raw_token(self, world, pending, bob_client):
        # Arrange
        from apps.infra.project_app.models import GuestAccessEvent

        _, raw = pending
        bob_client.get(f"/invitations/guest/{raw}/")
        # Act
        leaked = GuestAccessEvent.objects.filter(path__contains=raw).exists()
        # Assert
        assert leaked is False

    def test_an_email_invite_cannot_be_redeemed_by_another_account(
        self, world, pending
    ):
        # Arrange
        from apps.infra.project_app.models import ProjectMembership

        _, raw = pending
        eve = _user("eve", guest=True)
        # Act
        _client_for(eve).post(f"/invitations/guest/{raw}/")
        # Assert
        assert not ProjectMembership.objects.filter(user=eve).exists()

    def test_a_refused_redemption_is_audited(self, world, pending):
        # Arrange
        from apps.infra.project_app.models import GuestAccessEvent

        _, raw = pending
        eve = _user("eve", guest=True)
        # Act
        _client_for(eve).post(f"/invitations/guest/{raw}/")
        # Assert
        assert GuestAccessEvent.objects.filter(
            user=eve, action="invite_opened_wrong_account"
        ).exists()

    def test_the_wrong_account_learns_nothing_about_the_project(self, world, pending):
        # Arrange
        _, raw = pending
        eve = _user("eve", guest=True)
        # Act
        response = _client_for(eve).get(f"/invitations/guest/{raw}/")
        # Assert
        assert b"seri-demo" not in response.content

    @pytest.mark.parametrize("kind", ["expired", "revoked", "unknown"])
    def test_dead_links_all_answer_the_same(self, world, pending, bob_client, kind):
        # Arrange
        from apps.infra.project_app.services import guest_access

        invite, raw = pending
        if kind == "expired":
            invite.link_expires_at = timezone.now() - timedelta(seconds=1)
            invite.save(update_fields=["link_expires_at"])
        elif kind == "revoked":
            guest_access.revoke_invite(invite, world["alice"])
        else:
            raw = "not-a-real-token"
        # Act
        response = bob_client.get(f"/invitations/guest/{raw}/")
        # Assert
        assert (
            response.status_code,
            b'data-guest-invite-state="invalid"' in response.content,
        ) == (404, True)

    def test_token_lookups_are_rate_limited(self, world):
        # Arrange
        from django.core.cache import cache

        from apps.infra.project_app.services.guest_access import (
            TOKEN_LOOKUPS_PER_WINDOW,
        )

        cache.clear()
        client = Client(REMOTE_ADDR="203.0.113.7")
        for i in range(TOKEN_LOOKUPS_PER_WINDOW):
            client.get(f"/invitations/guest/guess-{i}/")
        # Act
        response = client.get("/invitations/guest/guess-last/")
        cache.clear()
        # Assert
        assert response.status_code == 429


# ---------------------------------------------------------------------------
# attacker role: what a guest session can reach
# ---------------------------------------------------------------------------


DENIED_FOR_GUESTS = [
    # cross-project access by guessing owners and slugs
    "/carol/secret/",
    "/carol/secret/api/file-tree/",
    "/alice/unshared/",
    "/alice/unshared/archive.zip",
    "/alice/",
    # settings and role editing of the invited project itself
    "/alice/seri-demo/settings/",
    "/alice/seri-demo/settings/members/",
    "/alice/seri-demo/edit/",
    "/alice/seri-demo/delete/",
    # copying, forking, compute, terminal
    "/alice/seri-demo/copy/",
    "/alice/seri-demo/jupyter/",
    "/alice/seri-demo/?mode=code",
    "/alice/seri-demo/?view=repository",
    "/alice/seri-demo/api/fork/",
    "/new/",
    "/console/",
    "/apps/console/",
    "/apps/my-projects/",
    "/chat/",
    # keys, SSH, billing, provider and MCP settings
    "/accounts/settings/api-keys/",
    "/accounts/settings/ssh-keys/",
    "/accounts/settings/billing/",
    "/accounts/settings/ai-providers/",
    "/accounts/settings/mcp-tools/",
    # the API surface that bypasses view checks
    "/api/v1/",
    "/api/project/check-name/",
    "/platform/api/",
    "/oauth/authorize/",
    # account linking would carry the guest into another identity
    "/auth/linked-accounts/",
]


class TestGuestGate:
    @pytest.mark.parametrize("path", DENIED_FOR_GUESTS)
    def test_a_guest_is_refused_everything_outside_its_project(
        self, accepted, bob_client, path
    ):
        # Arrange
        url = path
        # Act
        response = bob_client.get(url)
        # Assert
        assert response.status_code == 403

    def test_api_refusals_are_json(self, accepted, bob_client):
        # Arrange
        url = "/api/v1/"
        # Act
        response = bob_client.get(url)
        # Assert
        assert response.json()["error"] == "guest_not_allowed"

    @pytest.mark.parametrize(
        "path",
        [
            "/alice/seri-demo/api/files/create/",
            "/alice/seri-demo/api/files/upload/",
            "/alice/seri-demo/api/git/commit/",
            "/alice/seri-demo/blob/README.md",
        ],
    )
    def test_a_viewer_cannot_write(self, accepted, bob_client, path):
        # Arrange
        url = path
        # Act
        response = bob_client.post(url, {})
        # Assert
        assert response.status_code == 403

    @pytest.mark.parametrize(
        "method,path",
        [
            ("get", "/alice/seri-demo/"),
            ("get", "/alice/seri-demo/api/file-tree/"),
            ("get", "/alice/seri-demo/blob/README.md"),
            ("post", "/alice/seri-demo/api/files/create/"),
            ("post", "/alice/seri-demo/api/git/commit/"),
        ],
    )
    def test_an_editor_may_read_and_write_its_project(
        self, world, accepted_editor, method, path
    ):
        # Arrange
        user = world["bob"]
        # Act
        decision = _decide(user, method, path)
        # Assert
        assert decision.allowed

    @pytest.mark.parametrize(
        "method,path",
        [
            ("post", "/alice/seri-demo/api/git/push/"),
            ("post", "/alice/seri-demo/api/files/symlink/"),
            ("post", "/alice/seri-demo/api/app/submit/"),
            ("get", "/alice/seri-demo/settings/"),
        ],
    )
    def test_some_actions_are_closed_even_to_an_editor(
        self, world, accepted_editor, method, path
    ):
        # Arrange
        user = world["bob"]
        # Act
        decision = _decide(user, method, path)
        # Assert
        assert not decision.allowed

    def test_the_file_viewer_api_opens_for_the_invited_project(self, world, accepted):
        # Arrange
        path = f"/api/workspace/file-content/README.md?project_id={world['demo'].pk}"
        # Act
        decision = _decide(world["bob"], "get", path)
        # Assert
        assert decision.allowed

    @pytest.mark.parametrize("target", ["secret", "unshared"])
    def test_the_file_viewer_api_refuses_a_guessed_project_id(
        self, world, accepted, bob_client, target
    ):
        # Arrange
        path = f"/api/workspace/file-content/README.md?project_id={world[target].pk}"
        # Act
        response = bob_client.get(path)
        # Assert
        assert response.status_code == 403

    def test_a_guest_gets_the_read_only_project_page_not_the_workspace(
        self, accepted, bob_client
    ):
        # Arrange
        url = "/alice/seri-demo/"
        # Act
        response = bob_client.get(url)
        # Assert
        assert b"data-project-tree-public" in response.content

    def test_the_root_sends_a_guest_to_its_projects(self, accepted, bob_client):
        # Arrange
        url = "/"
        # Act
        response = bob_client.get(url)
        # Assert
        assert response.headers["Location"] == "/invitations/guest/"

    def test_a_denied_request_is_audited_with_path_and_status(
        self, world, accepted, bob_client
    ):
        # Arrange
        from apps.infra.project_app.models import GuestAccessEvent

        # Act
        bob_client.get("/carol/secret/")
        # Assert
        assert GuestAccessEvent.objects.filter(
            user=world["bob"], action="denied", path="/carol/secret/", status_code=403
        ).exists()

    def test_an_allowed_request_is_audited(self, world, accepted, bob_client):
        # Arrange
        from apps.infra.project_app.models import GuestAccessEvent

        # Act
        bob_client.get("/invitations/guest/")
        # Assert
        assert GuestAccessEvent.objects.filter(
            user=world["bob"], action="request", path="/invitations/guest/"
        ).exists()

    def test_a_full_account_is_not_gated(self, world):
        # Arrange
        client = _client_for(world["alice"])
        # Act
        response = client.get("/accounts/settings/api-keys/")
        # Assert
        assert response.status_code != 403


# ---------------------------------------------------------------------------
# attacker role: expired-guest sessions
# ---------------------------------------------------------------------------


@pytest.fixture
def expired(accepted):
    invite, raw, membership = accepted
    membership.expires_at = timezone.now() - timedelta(seconds=1)
    membership.save(update_fields=["expires_at"])
    return invite, raw, membership


class TestExpiry:
    @pytest.mark.parametrize("check", ["can_view", "can_edit"])
    def test_an_expired_membership_grants_nothing_before_any_sweep(
        self, world, expired, check
    ):
        # Arrange
        project = world["demo"]
        # Act
        granted = getattr(project, check)(world["bob"])
        # Assert
        assert granted is False

    def test_an_open_session_is_refused_once_access_expires(self, expired, bob_client):
        # Arrange
        url = "/alice/seri-demo/"
        # Act
        response = bob_client.get(url)
        # Assert
        assert response.status_code == 403

    def test_the_next_request_deletes_the_expired_membership(
        self, world, expired, bob_client
    ):
        # Arrange
        from apps.infra.project_app.models import ProjectMembership

        # Act
        bob_client.get("/invitations/guest/")
        # Assert
        assert not ProjectMembership.objects.filter(user=world["bob"]).exists()

    def test_expiry_is_recorded(self, expired, bob_client):
        # Arrange
        from apps.infra.project_app.models import GuestAccessEvent

        # Act
        bob_client.get("/invitations/guest/")
        # Assert
        assert GuestAccessEvent.objects.filter(action="access_expired").exists()

    def test_the_periodic_sweep_expires_everyone(self, expired):
        # Arrange
        from apps.infra.project_app.tasks import expire_guest_access

        # Act
        removed = expire_guest_access()
        # Assert
        assert removed == 1

    def test_the_sweep_never_touches_a_permanent_collaborator(self, world):
        # Arrange
        from apps.infra.project_app.models import ProjectMembership
        from apps.infra.project_app.services.guest_access import expire_due_access

        ProjectMembership.objects.create(
            project=world["demo"],
            user=world["carol"],
            role="collaborator",
            permission_level="write",
        )
        # Act
        expire_due_access()
        # Assert
        assert world["demo"].can_edit(world["carol"])


# ---------------------------------------------------------------------------
# attacker role: privilege escalation by editing one's own role / settings
# ---------------------------------------------------------------------------


class TestEscalation:
    @pytest.mark.parametrize(
        "path,data",
        [
            (
                "/alice/seri-demo/settings/",
                {
                    "action": "add_collaborator",
                    "collaborator_username": "bob",
                    "collaborator_role": "admin",
                },
            ),
            (
                "/alice/seri-demo/settings/",
                {"action": "update_visibility", "visibility": "public"},
            ),
            (
                "/alice/seri-demo/settings/guests/",
                {"action": "invite", "role": "editor"},
            ),
        ],
    )
    def test_a_guest_cannot_post_to_the_owner_settings(
        self, accepted, bob_client, path, data
    ):
        # Arrange
        payload = data
        # Act
        response = bob_client.post(path, payload)
        # Assert
        assert response.status_code == 403

    def test_the_role_stays_read_only_after_the_attempt(self, accepted, bob_client):
        # Arrange
        _, _, membership = accepted
        bob_client.post(
            "/alice/seri-demo/settings/",
            {
                "action": "add_collaborator",
                "collaborator_username": "bob",
                "collaborator_role": "admin",
            },
        )
        # Act
        membership.refresh_from_db()
        # Assert
        assert membership.permission_level == "read"

    def test_a_guest_cannot_revoke_even_past_the_gate(self, world, accepted):
        # Arrange
        from apps.infra.project_app.services import guest_access

        invite, _, _ = accepted
        # Act
        call = lambda: guest_access.revoke_invite(invite, world["bob"])  # noqa: E731
        # Assert
        with pytest.raises(guest_access.GuestAccessError):
            call()

    def test_another_full_account_cannot_manage_guests(self, world):
        # Arrange
        client = _client_for(world["carol"])
        # Act
        response = client.post(
            "/alice/seri-demo/settings/guests/", {"action": "invite", "role": "editor"}
        )
        # Assert
        assert response.status_code == 404

    def test_an_owner_cannot_revoke_another_projects_invite_by_id(self, world):
        # Arrange
        from apps.infra.project_app.services import guest_access

        foreign, _ = guest_access.create_invite(
            world["secret"], world["carol"], email="x@example.org"
        )
        client = _client_for(world["alice"])
        # Act
        response = client.post(
            "/alice/seri-demo/settings/guests/",
            {"action": "revoke", "invite_id": str(foreign.pk)},
        )
        # Assert
        assert response.status_code == 404

    def test_a_guest_cannot_extend_its_access_with_a_second_invite(
        self, world, accepted
    ):
        # Arrange
        from apps.infra.project_app.services import guest_access

        invite2, _ = _invite(world, days=365)
        # Act
        call = lambda: guest_access.accept_invite(invite2, world["bob"])  # noqa: E731
        # Assert
        with pytest.raises(guest_access.GuestAccessError):
            call()


# ---------------------------------------------------------------------------
# attacker role: keys, Gitea, websockets, payment funnel
# ---------------------------------------------------------------------------


class TestNoProgrammaticOrGitAccess:
    def test_a_guest_cannot_mint_an_api_key(self, world):
        # Arrange
        from apps.infra.accounts_app.models import APIKey
        from apps.infra.accounts_app.models.api_key import APIKeyLimitReached

        # Act
        call = lambda: APIKey.create_key(world["bob"], "k")  # noqa: E731
        # Assert
        with pytest.raises(APIKeyLimitReached):
            call()

    def test_an_existing_key_of_a_guest_stops_working(self, world):
        # Arrange
        from apps.infra.accounts_app.models import APIKey

        key = APIKey.objects.create(
            user=world["bob"],
            name="old",
            key_prefix="scitex_0000000a",
            key_hash="0" * 64,
        )
        # Act
        valid = key.is_valid()
        # Assert
        assert valid is False

    @pytest.mark.parametrize("who,expected", [("bob", False), ("alice", True)])
    def test_gitea_and_linux_accounts_are_for_full_accounts_only(
        self, world, who, expected
    ):
        # Arrange
        from apps.infra.accounts_app.signals import should_provision_external_accounts

        profile = world[who].profile
        # Act
        provision = should_provision_external_accounts(profile)
        # Assert
        assert provision is expected

    def test_a_guest_owes_no_payment(self, world):
        # Arrange
        from apps.infra.auth_app.models import OnboardingState
        from apps.infra.auth_app.onboarding import payment_required

        OnboardingState.objects.create(
            user=world["bob"], step=OnboardingState.Step.PAYMENT
        )
        # Act
        required = payment_required(world["bob"])
        # Assert
        assert required is False

    def test_a_verified_guest_lands_on_its_projects(self, world):
        # Arrange
        from apps.infra.auth_app.models import OnboardingState
        from apps.infra.auth_app.onboarding import next_url

        OnboardingState.objects.create(
            user=world["bob"], step=OnboardingState.Step.PAYMENT
        )
        # Act
        url = next_url(world["bob"])
        # Assert
        assert url == "/invitations/guest/"


@pytest.mark.parametrize(
    "user",
    [
        None,
        type("Anon", (), {"is_authenticated": False})(),
        type("SignedIn", (), {"is_authenticated": True})(),
    ],
)
def test_is_guest_is_false_for_anything_without_a_guest_profile(user):
    # Arrange
    from apps.infra.project_app.services.guest_access import is_guest

    # Act
    result = is_guest(user)
    # Assert
    assert result is False


def _websocket_outcome(user):
    import asyncio

    from channels.generic.websocket import WebsocketConsumer
    from channels.testing import WebsocketCommunicator

    from apps.infra.project_app.middleware_guest import GuestWebsocketGuard

    class Accepting(WebsocketConsumer):
        def connect(self):
            self.accept()

    async def connect():
        communicator = WebsocketCommunicator(
            GuestWebsocketGuard(Accepting.as_asgi()), "/ws/console/terminal/"
        )
        communicator.scope["user"] = user
        # The guard asks and writes the database first; one second (the
        # default) was too short on a busy machine.
        connected, code = await communicator.connect(timeout=30)
        await communicator.disconnect()
        return connected, code

    return asyncio.run(connect())


@pytest.mark.django_db(transaction=True)
def test_a_guest_websocket_is_refused():
    # Arrange
    bob = _user("wsbob", guest=True)
    # Act
    outcome = _websocket_outcome(bob)
    # Assert
    assert outcome == (False, 4403)


@pytest.mark.django_db(transaction=True)
def test_a_full_account_websocket_is_not_refused_by_the_guard():
    # Arrange
    alice = _user("wsalice")
    # Act
    connected, _ = _websocket_outcome(alice)
    # Assert
    assert connected is True


# ---------------------------------------------------------------------------
# dev walk 2026-12-12 (browser-found defects; browser tests in
# tests/e2e/playwright/test_guest_access_browser.py)
# ---------------------------------------------------------------------------


class TestDevWalkFixes:
    def test_an_email_invite_is_actually_mailed(self, world):
        # Arrange
        from django.core import mail

        client = _client_for(world["alice"])
        # Act
        client.post(
            "/alice/seri-demo/settings/guests/",
            {"action": "invite", "email": "partner@example.org", "role": "viewer",
             "access_days": "30"},
        )
        # Assert
        assert [m.to for m in mail.outbox] == [["partner@example.org"]]

    @pytest.mark.parametrize(
        "marker",
        [b'id="stx-shell-ai-fab"', b'id="pane-editor"', b'id="quick-feedback"',
         b"global-ai-chat"],
    )
    def test_the_guest_page_leaves_out_what_a_guest_cannot_use(
        self, accepted, bob_client, marker
    ):
        # Arrange
        url = "/alice/seri-demo/"
        # Act
        response = bob_client.get(url)
        # Assert
        assert marker not in response.content

    def test_the_guest_page_has_exactly_one_file_tree(self, accepted, bob_client):
        # Arrange
        url = "/alice/seri-demo/"
        # Act
        response = bob_client.get(url)
        # Assert
        assert response.content.count(b'id="ws-worktree-tree"') == 1

    def test_the_pane_says_shared_with_you(self, accepted, bob_client):
        # Arrange
        url = "/alice/seri-demo/"
        # Act
        response = bob_client.get(url)
        # Assert
        assert b'data-project-tree-label="shared"' in response.content

    def test_a_path_the_owner_cannot_open_either_answers_the_guest_the_same(
        self, world, accepted, bob_client
    ):
        # Arrange: the dev walk read a 403 on /raw/... as "guest blocked"; no
        # such route exists for anyone
        url = "/alice/seri-demo/raw/main/notes/results.md"
        owner_status = _client_for(world["alice"]).get(url).status_code
        # Act
        response = bob_client.get(url)
        # Assert
        assert response.status_code == owner_status

    @pytest.mark.parametrize(
        "marker",
        [b'data-guest-list="access"', b'data-guest-remove-access="bob"',
         b'data-guest-list="pending"', b"data-guest-cancel-invite="],
    )
    def test_settings_separate_people_from_pending_invites(
        self, world, accepted, marker
    ):
        # Arrange
        from apps.infra.project_app.services import guest_access

        guest_access.create_invite(world["demo"], world["alice"], email="", role="editor")
        client = _client_for(world["alice"])
        # Act
        page = client.get("/alice/seri-demo/settings/")
        # Assert
        assert marker in page.content

    def test_accept_survives_the_browsers_origin_check(self, world, pending):
        # Arrange: a real browser sends Origin; with no-referrer it sent "null"
        from django.test import Client

        _, raw = pending
        client = Client(enforce_csrf_checks=True)
        client.force_login(world["bob"])
        page = client.get(f"/invitations/guest/{raw}/")
        token = page.cookies["csrftoken"].value
        # Act
        response = client.post(
            f"/invitations/guest/{raw}/",
            {"csrfmiddlewaretoken": token},
            HTTP_ORIGIN="http://testserver",
            HTTP_REFERER=f"http://testserver/invitations/guest/{raw}/",
        )
        # Assert
        assert (page.headers["Referrer-Policy"], response.status_code) == (
            "same-origin",
            302,
        )

