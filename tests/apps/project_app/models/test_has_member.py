"""``Project.has_member``: a membership that ended is none, wherever it is asked."""

import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.test import Client
from django.utils import timezone

from apps.infra.project_app.models import Project, ProjectMembership

APPS = Path(__file__).parents[4] / "apps"

#: ``project.collaborators`` to list people, not to let somebody in.
LISTS = {"detail_views.py", "form.py"}


@pytest.fixture
def member_until(db):
    def make(hours):
        owner = User.objects.create_user("has-owner")
        guest = User.objects.create_user("has-guest")
        project = Project.objects.create(
            name="shared", slug="shared", owner=owner, visibility="private"
        )
        until = None if hours is None else timezone.now() + timedelta(hours=hours)
        ProjectMembership.objects.create(
            project=project, user=guest, permission_level="read", expires_at=until
        )
        return guest, project

    return make


@pytest.mark.parametrize("hours, counts", [(None, True), (1, True), (-1, False)])
def test_a_member_is_one_until_the_membership_ends(member_until, hours, counts):
    # Arrange
    guest, project = member_until(hours)
    # Act
    answer = project.has_member(guest)
    # Assert
    assert answer is counts


def test_a_visitor_is_no_member(member_until):
    # Arrange
    _guest, project = member_until(None)
    # Act
    answer = project.has_member(AnonymousUser())
    # Assert
    assert answer is False


@pytest.mark.parametrize("hours, status", [(1, 200), (-1, 404)])
def test_the_projects_page_opens_until_then(member_until, hours, status):
    # Arrange
    guest, project = member_until(hours)
    client = Client()
    client.force_login(guest)
    # Act
    response = client.get("/has-owner/shared/api/git/status/")
    # Assert
    assert response.status_code == status


def test_no_access_check_asks_the_relation_itself():
    # Arrange
    asks = re.compile(r"project\.collaborators\.(?!exclude)|in [\w.]*project\.collaborators")
    # Act
    found = [
        str(path.relative_to(APPS))
        for path in APPS.rglob("*.py")
        if "migrations" not in path.parts
        and path.name not in LISTS
        and asks.search(path.read_text(encoding="utf-8"))
    ]
    # Assert
    assert found == []
