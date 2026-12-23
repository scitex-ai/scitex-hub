"""Who settles a review ticket: whoever opened it, or the project's owner in person.

On the ticket's page, on the ordinary issue page and with an API key alike. A
paper's author replies and marks it addressed; the finding stays the reviewer's.
"""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client
from scitex_agentic_journal import open_review as aj

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Issue, Project, ProjectMembership
from apps.infra.project_app.services import review_tickets as rt

pytestmark = pytest.mark.skipif(
    not aj.is_compatible("2.0"),
    reason="scitex-agentic-journal below 0.5.0 lets the paper's authors settle",
)


class Paper:
    """A private project open for review, with one ticket of the reviewer."""

    def __init__(self):
        tag = uuid.uuid4().hex[:8]
        self.people = {
            name: User.objects.create_user(username=f"{name}-{tag}", password="x")
            for name in ("owner", "author", "reviewer")
        }
        self.project = Project.objects.create(
            slug=f"p-{tag}", owner=self.people["owner"], name="P", visibility="private"
        )
        for name, level in (("author", "write"), ("reviewer", "read")):
            ProjectMembership.objects.create(
                project=self.project, user=self.people[name], permission_level=level
            )
        rt.submit(self.project, self.people["owner"], "")
        self.ticket = rt.open_ticket(
            self.project,
            rt.Poster(user=self.people["reviewer"], via="agent"),
            title="No scale",
            body="the reviewer's words",
            kind="concern",
        )

    def url(self, rest: str) -> str:
        return f"/{self.project.owner.username}/{self.project.slug}/{rest}"

    def in_browser(self, name) -> Client:
        client = Client()
        client.force_login(self.people[name])
        return client

    def close_on_the_issue_page(self, name) -> int:
        """The answer's status; the ticket is open again afterwards."""
        path = self.url(f"issues/api/{self.ticket.number}/close/")
        status = self.in_browser(name).post(path).status_code
        Issue.objects.filter(pk=self.ticket.pk).update(state="open")
        return status

    def resolve_with_a_key(self, name) -> int:
        _row, key = APIKey.create_key(self.people[name], "k", ["*"])
        ticket = f"{self.project.owner.username}~{self.project.slug}"
        answer = Client().generic(
            "PATCH",
            f"/api/v1/hub/reviews/{ticket}~{self.ticket.number}",
            json.dumps({"status": "resolved"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {key}",
            HTTP_IDEMPOTENCY_KEY=uuid.uuid4().hex,
        )
        Issue.objects.filter(pk=self.ticket.pk).update(state="open")
        return answer.status_code


@pytest.fixture
def paper(db):
    paper = Paper()
    yield paper
    for user in paper.people.values():
        shutil.rmtree(
            Path(settings.BASE_DIR) / "data/users" / user.username, ignore_errors=True
        )


def test_an_author_cannot_close_a_ticket_on_the_issue_page(paper):
    # Arrange
    names = ("owner", "author", "reviewer")
    # Act
    answers = {name: paper.close_on_the_issue_page(name) for name in names}
    # Assert
    assert answers == {"owner": 200, "author": 403, "reviewer": 200}


def test_with_a_key_only_the_reviewer_resolves(paper):
    # Arrange
    names = ("owner", "author", "reviewer")
    # Act
    answers = {name: paper.resolve_with_a_key(name) for name in names}
    # Assert
    assert answers == {"owner": 403, "author": 403, "reviewer": 200}


def test_the_page_offers_the_button_to_those_who_may(paper):
    # Arrange
    path = paper.url(f"issues/{paper.ticket.number}/")
    # Act
    offered = {
        name: "btn-close-issue" in paper.in_browser(name).get(path).content.decode()
        for name in ("owner", "author", "reviewer")
    }
    # Assert
    assert offered == {"owner": True, "author": False, "reviewer": True}


@pytest.mark.parametrize("name", ["owner", "author"])
def test_nobody_rewrites_the_reviewers_words(paper, name):
    # Arrange
    path = paper.url(f"issues/{paper.ticket.number}/edit/")
    # Act
    paper.in_browser(name).post(path, {"title": "fine", "description": "all good"})
    # Assert
    paper.ticket.refresh_from_db()
    assert paper.ticket.description == "the reviewer's words"


def test_an_author_still_closes_an_ordinary_issue(paper):
    # Arrange
    issue = Issue.objects.create(
        project=paper.project, title="T", author=paper.people["reviewer"]
    )
    path = paper.url(f"issues/api/{issue.number}/close/")
    # Act
    answer = paper.in_browser("author").post(path)
    # Assert
    assert answer.status_code == 200


# EOF
