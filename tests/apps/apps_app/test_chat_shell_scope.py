"""The chat shell receives only the authorized chat project."""

import pytest
from django.contrib.auth.models import User
from django.test import RequestFactory

from apps.infra.project_app.models import Project
from apps.workspace.apps_app.views.launcher import launcher_context


@pytest.fixture
def projects(db):
    user, owner = User.objects.bulk_create(
        [User(username="chat-shell-user"), User(username="chat-shell-owner")]
    )
    active, shared, private = Project.objects.bulk_create(
        [
            Project(owner=user, name="Active", slug="active"),
            Project(owner=owner, name="Shared", slug="shared"),
            Project(owner=owner, name="Private", slug="private"),
        ]
    )
    shared.collaborators.add(user)
    return user, active, shared, private


def _context(user, **params):
    request = RequestFactory().get("/chat/", params)
    request.user = user
    request.session = {"current_project_slug": "active"}
    return launcher_context(request)


def test_unscoped_chat_uses_active_project(projects):
    user, active, _, _ = projects
    assert _context(user)["chat_shell_project"] == active


def test_explicit_shared_chat_project_overrides_active_project(projects):
    user, _, shared, _ = projects
    assert _context(user, project="chat-shell-owner/shared")["chat_shell_project"] == shared


def test_inaccessible_chat_project_does_not_fall_back(projects):
    user, _, _, _ = projects
    assert _context(user, project="chat-shell-owner/private")["chat_shell_project"] is None


def test_ambiguous_chat_project_does_not_open_a_shell(projects):
    user, _, _, _ = projects
    context = _context(user, project=["active", "chat-shell-owner/shared"])
    assert context["chat_shell_project"] is None


def test_embedded_chat_renders_the_authorized_project_shell(projects, client):
    user, _, shared, _ = projects
    client.force_login(user)

    response = client.get("/chat/", {"embed": "1", "project": "chat-shell-owner/shared"})

    assert (
        response.status_code,
        b'id="chat-shell"' in response.content,
        f'data-project-id="{shared.pk}"'.encode() in response.content,
    ) == (200, True, True)


def test_embedded_chat_omits_an_unauthorized_project_shell(projects, client):
    user, _, _, _ = projects
    client.force_login(user)

    response = client.get("/chat/", {"embed": "1", "project": "chat-shell-owner/private"})

    assert (response.status_code, b'id="chat-shell"' in response.content) == (200, False)
