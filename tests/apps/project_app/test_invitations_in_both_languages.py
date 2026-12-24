#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/apps/project_app/test_invitations_in_both_languages.py
"""Invitation pages, mails and notices speak the language of the request.

Each Japanese case has an English one, so a missing catalogue entry (Django
then shows the English without a word) cannot pass silently.
"""

from __future__ import annotations

import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest
from django.contrib.messages import get_messages
from django.core import mail
from django.core.management import call_command
from django.test import Client
from django.utils import translation

PROJECT_ROOT = Path(__file__).resolve().parents[3]
LANGUAGES = ("ja", "en")

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    result = subprocess.run(
        [sys.executable, str(script)], cwd=PROJECT_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()
    yield


def _user(username, **names):
    from django.contrib.auth import get_user_model

    return get_user_model().objects.create_user(
        username=username, email=f"{username}@example.org", password="pw-x", **names
    )


def _client(user, language):
    client = Client()
    if user is not None:
        client.force_login(user)
    client.cookies["django_language"] = language
    return client


@pytest.fixture
def alice():
    return _user("alice", first_name="<b>Alice</b>")


@pytest.fixture
def project(alice):
    from apps.infra.project_app.models import Project

    return Project.objects.create(
        name="demo", slug="demo", title="R&D", owner=alice, visibility="private"
    )


def _notices(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


# --- guest invites ---------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "role", "shown"),
    [
        ("ja", "viewer", "閲覧のみ"),
        ("ja", "editor", "編集可"),
        ("en", "viewer", "Viewer"),
        ("en", "editor", "Editor"),
    ],
)
def test_guest_invite_page_names_the_role(project, alice, language, role, shown):
    # Arrange
    from apps.infra.project_app.services import guest_access

    _, raw = guest_access.create_invite(
        project, alice, email="", role=role, access_days=30
    )
    # Act
    response = _client(None, language).get(f"/invitations/guest/{raw}/", follow=True)
    # Assert
    assert f'<dd data-guest-fact="role">{shown}</dd>' in response.content.decode()


def _invite_by_mail(client, days="30", role="viewer"):
    return client.post(
        "/alice/demo/settings/guests/",
        {
            "action": "invite",
            "email": "partner@example.org",
            "role": role,
            "access_days": days,
        },
    )


@pytest.mark.parametrize(
    ("language", "subject", "lead", "button", "notice"),
    [
        (
            "ja",
            "<b>Alice</b> さんが、SciTeX のプロジェクトを共有しました",
            "権限は「閲覧のみ」、利用期間は 30 日間です。",
            ">招待を開く</a>",
            "partner@example.org に招待を送りました。",
        ),
        (
            "en",
            "<b>Alice</b> shared a project with you on SciTeX",
            "as a viewer for 30 days.",
            ">Open the invite</a>",
            "Invite sent to partner@example.org.",
        ),
    ],
)
def test_guest_invite_mail_is_in_the_language_of_the_owner(
    project, alice, language, subject, lead, button, notice
):
    # Arrange
    client = _client(alice, language)
    # Act
    response = _invite_by_mail(client)
    # Assert
    (message,) = mail.outbox
    html = message.alternatives[0][0]
    assert (message.subject, lead in html, button in html, _notices(response)) == (
        subject,
        True,
        True,
        [notice],
    )


@pytest.mark.parametrize("language", LANGUAGES)
def test_names_in_the_guest_invite_mail_are_escaped(project, alice, language):
    # Arrange
    client = _client(alice, language)
    # Act
    _invite_by_mail(client)
    # Assert
    html = mail.outbox[0].alternatives[0][0]
    assert ("&lt;b&gt;Alice" in html, "<b>Alice" in html, "R&amp;D" in html) == (
        True,
        False,
        True,
    )


def test_one_day_is_counted_in_the_singular(project, alice):
    # Arrange
    client = _client(alice, "en")
    # Act
    _invite_by_mail(client, days="1")
    # Assert
    assert "expires in 1 day)." in mail.outbox[0].body


@pytest.mark.parametrize(
    ("language", "notice"),
    [
        ("ja", "「閲覧のみ」「コメント可」「編集可」のどれかを選んでください。"),
        ("en", "Choose viewer, commenter or editor."),
    ],
)
def test_a_refused_guest_invite_says_why(project, alice, language, notice):
    # Arrange
    client = _client(alice, language)
    # Act
    response = _invite_by_mail(client, role="boss")
    # Assert
    assert _notices(response) == [notice]


def _refusal_shown_to_the_owner(project, alice):
    """What a Japanese owner reads when accepting their own invite."""
    from apps.infra.project_app.services import guest_access

    invite, _ = guest_access.create_invite(project, alice, email="")
    with translation.override("ja"):
        try:
            guest_access.accept_invite(invite, alice)
        except guest_access.GuestAccessError as refused:
            return str(refused.message)
    return None


def test_a_refused_acceptance_is_explained_in_japanese(project, alice):
    # Arrange
    # Act
    shown = _refusal_shown_to_the_owner(project, alice)
    # Assert
    assert shown == "あなたはこのプロジェクトのオーナーです。"


def test_a_refused_acceptance_is_recorded_in_english(project, alice):
    # Arrange
    from apps.infra.project_app.models import GuestAccessEvent

    # Act
    _refusal_shown_to_the_owner(project, alice)
    # Assert
    event = GuestAccessEvent.objects.get(action="accept_refused")
    assert event.detail["reason"] == "You already own this project."


# --- collaborator invitations ----------------------------------------------


@pytest.fixture
def bob():
    return _user("bob")


def _invite_bob(client, role="collaborator"):
    return client.post(
        "/alice/demo/settings/",
        {
            "action": "add_collaborator",
            "collaborator_username": "bob",
            "collaborator_role": role,
        },
    )


@pytest.mark.parametrize(
    ("language", "subject", "role", "notice"),
    [
        (
            "ja",
            "alice さんが、demo の共同作業に招待しています",
            "<strong>役割:</strong> 共同作業者 (編集可)",
            "✓ bob さんに招待を送りました。bob@example.org にメールが届きます。",
        ),
        (
            "en",
            "alice invited you to collaborate on demo",
            "<strong>Role:</strong> Collaborator (Read/Write)",
            "✓ Invitation sent to bob! They'll receive an email at bob@example.org",
        ),
    ],
)
def test_collaborator_mail_is_in_the_language_of_the_owner(
    project, alice, bob, language, subject, role, notice
):
    # Arrange
    client = _client(alice, language)
    # Act
    response = _invite_bob(client)
    # Assert
    (message,) = mail.outbox
    assert (
        message.subject,
        role in message.alternatives[0][0],
        _notices(response),
    ) == (subject, True, [notice])


@pytest.mark.parametrize("answer", ["accept", "decline"])
def test_collaborator_mail_links_to_both_answers(project, alice, bob, answer):
    # Arrange
    from apps.infra.project_app.models import ProjectInvitation

    # Act
    _invite_bob(_client(alice, "ja"))
    # Assert
    token = ProjectInvitation.objects.get(invited_user=bob).token
    html = mail.outbox[0].alternatives[0][0]
    assert f'href="http://testserver/invitations/{token}/{answer}/"' in html


@pytest.mark.parametrize(
    ("language", "role", "access"),
    [("ja", "共同作業者", "編集可"), ("en", "Collaborator", "Read/Write")],
)
def test_collaborator_invitation_page_names_role_and_access(
    project, alice, bob, language, role, access
):
    # Arrange
    from apps.infra.project_app.models import ProjectInvitation

    invitation = ProjectInvitation.objects.create(
        project=project, invited_user=bob, invited_by=alice
    )
    # Act
    response = _client(bob, language).get(f"/invitations/{invitation.token}/accept/")
    # Assert
    html = response.content.decode()
    assert (
        f'data-invite-fact="role">{role}<' in html,
        f'data-invite-fact="access">{access}<' in html,
    ) == (True, True)


def test_translated_role_names_ask_for_no_migration():
    # Arrange
    out = StringIO()
    # Act
    call_command("makemigrations", "project_app", dry_run=True, stdout=out)
    # Assert
    assert "No changes detected" in out.getvalue()


# --- a notice with a value typed by the user -------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_typed_value_in_a_notice_is_not_marked_safe(project, alice, language):
    # Arrange
    client = _client(alice, language)
    # Act
    response = client.post(
        "/alice/demo/settings/",
        {"action": "add_collaborator", "collaborator_username": "<i>x</i>"},
    )
    (message,) = list(get_messages(response.wsgi_request))
    # Assert
    assert ("<i>x</i>" in str(message), hasattr(message.message, "__html__")) == (
        True,
        False,
    )


# EOF
