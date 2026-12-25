#!/usr/bin/env python3
"""Guest access: defects a dev re-walk found after #1517 was patched onto dev.

1-2. The guest flag came from a settings-registered context processor; dev
     received the templates but not that one settings hunk, so guests got the
     full workspace (a second hidden file tree captured theirs) and the AI /
     console widgets. The flag now comes from the guest gate itself.
3.   An owner page drawn before the guest accepted offered "Cancel invite";
     clicking it removed the now-active guest. Revoke now refuses when the
     invite's state differs from what the owner saw.

Fixtures are shared with test_guest_access.py.
"""

from __future__ import annotations

import pytest

from tests.apps.project_app.test_guest_access import (  # noqa: F401  (fixtures)
    _client_for,
    accepted,
    bob_client,
    pending,
    world,
)

pytestmark = pytest.mark.django_db


def test_the_guest_flag_does_not_need_a_settings_line():
    # Arrange
    from django.conf import settings

    processors = settings.TEMPLATES[0]["OPTIONS"]["context_processors"]
    # Act
    guest_processors = [name for name in processors if "guest" in name]
    # Assert
    assert guest_processors == []


def test_the_gate_marks_a_guest_request(accepted, bob_client):
    # Arrange
    url = "/alice/seri-demo/"
    # Act
    response = bob_client.get(url)
    # Assert
    assert response.wsgi_request.is_guest_account is True


@pytest.mark.parametrize(
    "marker", [b'id="pane-editor"', b"global-ai-chat", b'id="stx-shell-ai-fab"']
)
def test_the_guest_page_leaves_out_the_workspace_and_ai(accepted, bob_client, marker):
    # Arrange
    url = "/alice/seri-demo/"
    # Act
    response = bob_client.get(url)
    # Assert
    assert marker not in response.content


def test_cancel_on_a_stale_page_keeps_a_guest_who_just_accepted(world, accepted):
    # Arrange: the owner's page still showed the invite as pending
    from apps.infra.project_app.models import ProjectMembership

    invite, _, _ = accepted
    client = _client_for(world["alice"])
    # Act
    client.post(
        "/alice/seri-demo/settings/guests/",
        {"action": "revoke", "invite_id": str(invite.pk), "expected_status": "pending"},
    )
    # Assert
    assert ProjectMembership.objects.filter(user=world["bob"]).exists()


def test_the_owner_is_told_the_guest_just_accepted(world, accepted):
    # Arrange
    invite, _, _ = accepted
    client = _client_for(world["alice"])
    # Act
    response = client.post(
        "/alice/seri-demo/settings/guests/",
        {"action": "revoke", "invite_id": str(invite.pk), "expected_status": "pending"},
        follow=True,
    )
    # Assert
    assert b"has just accepted this invite" in response.content


def test_remove_access_on_a_current_page_removes_it(world, accepted):
    # Arrange
    from apps.infra.project_app.models import ProjectMembership

    invite, _, _ = accepted
    client = _client_for(world["alice"])
    # Act
    client.post(
        "/alice/seri-demo/settings/guests/",
        {
            "action": "revoke",
            "invite_id": str(invite.pk),
            "expected_status": "accepted",
        },
    )
    # Assert
    assert not ProjectMembership.objects.filter(user=world["bob"]).exists()


def test_cancel_on_a_current_page_cancels_a_pending_invite(world, pending):
    # Arrange
    from apps.infra.project_app.models import GuestInvite

    invite, _ = pending
    client = _client_for(world["alice"])
    # Act
    client.post(
        "/alice/seri-demo/settings/guests/",
        {"action": "revoke", "invite_id": str(invite.pk), "expected_status": "pending"},
    )
    # Assert
    assert GuestInvite.objects.get(pk=invite.pk).status == GuestInvite.STATUS_REVOKED
