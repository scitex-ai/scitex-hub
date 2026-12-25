"""An issue's page tells its history; who may not see the project learns nothing."""

from __future__ import annotations

import shutil
import threading
import uuid
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client

from apps.infra.project_app.models import Issue, Project, ProjectMembership

VERBS = ("comment", "close", "reopen", "assign", "label", "milestone")


@pytest.fixture
def people(db):
    """A private project of *owner*; *writer* is a member, *stranger* is not."""
    tag = uuid.uuid4().hex[:8]
    users = {
        name: User.objects.create_user(username=f"{name}-{tag}", password="x")
        for name in ("owner", "writer", "stranger")
    }
    project = Project.objects.create(
        slug=f"p-{tag}", owner=users["owner"], name="P", visibility="private"
    )
    ProjectMembership.objects.create(
        project=project, user=users["writer"], permission_level="comment"
    )
    yield users, project
    for user in users.values():
        shutil.rmtree(
            Path(settings.BASE_DIR) / "data/users" / user.username, ignore_errors=True
        )


def _as(user) -> Client:
    client = Client()
    client.force_login(user)
    return client


def _url(project, rest="") -> str:
    return f"/{project.owner.username}/{project.slug}/issues/{rest}"


def test_the_page_says_who_closed_the_issue(people):
    # Arrange
    users, project = people
    issue = Issue.objects.create(project=project, title="T", author=users["writer"])
    issue.close(users["owner"])
    # Act
    page = _as(users["writer"]).get(_url(project, f"{issue.number}/")).content.decode()
    # Assert
    line = page.split('class="issue-event"')[1].split("</div>")[0]
    assert (users["owner"].username in line, "closed this issue" in line) == (
        True,
        True,
    )


def test_comments_and_events_stand_in_the_order_they_happened(people):
    # Arrange
    users, project = people
    client = _as(users["writer"])
    issue = Issue.objects.create(project=project, title="T", author=users["writer"])
    client.post(_url(project, f"{issue.number}/comment/"), {"content": "first words"})
    issue.close(users["owner"])
    client.post(_url(project, f"{issue.number}/comment/"), {"content": "last words"})
    # Act
    page = client.get(_url(project, f"{issue.number}/")).content.decode()
    # Assert
    at = [page.index(w) for w in ("first words", "closed this issue", "last words")]
    assert at == sorted(at)


@pytest.mark.parametrize("verb", VERBS)
def test_a_stranger_cannot_tell_an_issue_from_a_missing_one(people, verb):
    # Arrange
    users, project = people
    issue = Issue.objects.create(project=project, title="T", author=users["owner"])
    client = _as(users["stranger"])
    # Act
    codes = {
        client.post(_url(project, f"api/{number}/{verb}/")).status_code
        for number in (issue.number, issue.number + 99)
    }
    # Assert
    assert codes == {404}


@pytest.mark.parametrize(
    "rest", ["", "{n}/", "{n}/edit/", "{n}/comment/", "api/search/"]
)
def test_a_stranger_gets_no_page(people, rest):
    # Arrange
    users, project = people
    issue = Issue.objects.create(project=project, title="T", author=users["owner"])
    # Act
    answer = _as(users["stranger"]).get(_url(project, rest.format(n=issue.number)))
    # Assert
    assert answer.status_code == 404


def test_an_author_without_access_can_no_longer_open_the_form(people):
    # Arrange
    users, project = people
    issue = Issue.objects.create(project=project, title="T", author=users["writer"])
    client = _as(users["writer"])
    before = client.get(_url(project, f"{issue.number}/edit/")).status_code
    ProjectMembership.objects.filter(user=users["writer"]).delete()
    # Act
    after = client.get(_url(project, f"{issue.number}/edit/")).status_code
    # Assert
    assert (before, after, issue.can_edit(users["writer"])) == (200, 404, False)


@pytest.mark.parametrize(
    "page, fields",
    [("labels/", {"name": "Typo"}), ("milestones/", {"title": "Round 2"})],
)
def test_saving_a_label_or_milestone_ends_on_its_page(people, page, fields):
    # Arrange
    users, project = people
    # Act
    answer = _as(users["owner"]).post(
        _url(project, page), {"action": "create", **fields}
    )
    # Assert
    assert (answer.status_code, answer["Location"]) == (302, _url(project, page))


def test_somebody_without_access_is_not_assigned(people):
    # Arrange
    users, project = people
    issue = Issue.objects.create(project=project, title="T", author=users["owner"])
    # Act
    answer = _as(users["owner"]).post(
        _url(project, f"api/{issue.number}/assign/"),
        {"user_id": users["stranger"].pk},
        content_type="application/json",
    )
    # Assert
    assert (answer.status_code, issue.assignees.count()) == (400, 0)


@pytest.mark.django_db(transaction=True)
def test_issues_created_at_once_get_a_number_each(people):
    # Arrange
    users, project = people
    if connection.vendor != "postgresql":
        pytest.skip("needs row locks")
    start, failed = threading.Barrier(6), []

    def create():
        try:
            start.wait()
            Issue.objects.create(project=project, title="T", author=users["owner"])
        except Exception as problem:  # noqa: BLE001
            failed.append(problem)
        finally:
            connection.close()

    threads = [threading.Thread(target=create) for _ in range(6)]
    # Act
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # Assert
    numbers = sorted(project.issues.values_list("number", flat=True))
    assert (failed, numbers) == ([], [1, 2, 3, 4, 5, 6])


# EOF
