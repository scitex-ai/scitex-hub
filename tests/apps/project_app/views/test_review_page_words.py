"""The review pages: all tickets first, in the reader's language, and who did what."""

from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client
from django.utils.html import strip_tags

from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.services import review_tickets as rt


@pytest.fixture
def review(db):
    """An open review with one resolved ticket and one that is open."""
    tag = uuid.uuid4().hex[:8]
    owner, reviewer = (
        User.objects.create_user(username=f"{name}-{tag}", password="x")
        for name in ("owner", "reviewer")
    )
    project = Project.objects.create(
        slug=f"p-{tag}", owner=owner, name="P", visibility="private"
    )
    ProjectMembership.objects.create(
        project=project, user=reviewer, permission_level="comment"
    )
    rt.submit(project, owner, "")
    poster = rt.Poster(user=reviewer, via="agent")
    tickets = [
        rt.open_ticket(project, poster, title=title, body="b", kind="concern")
        for title in ("first finding", "second finding")
    ]
    author = rt.Poster(user=owner, via="human")
    rt.reply(tickets[0], author, body="the answer")
    rt.set_status(tickets[0], owner, "addressed", via="human")
    rt.set_status(tickets[0], reviewer, "resolved", via="agent")
    yield owner, reviewer, project, tickets
    for user in (owner, reviewer):
        shutil.rmtree(
            Path(settings.BASE_DIR) / "data/users" / user.username, ignore_errors=True
        )


def _page(user, project, rest="", language="en") -> str:
    client = Client()
    client.force_login(user)
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
    path = f"/{project.owner.username}/{project.slug}/review/{rest}"
    return client.get(path).content.decode()


def _events(page: str) -> list[str]:
    found = re.findall(r'<div class="rv-event[^>]*>(.*?)</div>', page, re.S)
    return [" ".join(strip_tags(row).split()) for row in found]


def test_the_page_opens_with_all_tickets(review):
    # Arrange
    owner, _reviewer, project, _tickets = review
    # Act
    page = _page(owner, project)
    # Assert
    assert ("first finding" in page, "second finding" in page) == (True, True)


def test_a_ticket_says_who_addressed_and_who_resolved_it(review):
    # Arrange
    owner, reviewer, project, tickets = review
    # Act
    events = _events(_page(owner, project, f"{tickets[0].number}/"))
    # Assert
    assert [re.sub(r" \d{4}-.*", "", event) for event in events] == [
        f"{owner.username} marked this as addressed",
        f"{reviewer.username} resolved this",
    ]


def test_marking_addressed_twice_stands_there_once(review):
    # Arrange
    owner, _reviewer, project, tickets = review
    for _time in range(2):
        rt.set_status(tickets[1], owner, "addressed", via="human")
    # Act
    events = _events(_page(owner, project, f"{tickets[1].number}/"))
    # Assert
    assert len(events) == 1


@pytest.mark.parametrize("rest", ["", "{n}/"])
def test_the_japanese_pages_have_no_english_words_of_their_own(review, rest):
    # Arrange
    owner, _reviewer, project, tickets = review
    # Act
    page = _page(owner, project, rest.format(n=tickets[0].number), language="ja")
    body = strip_tags(page.split('class="rv-wrap"', 1)[1].split("{% endblock", 1)[0])
    # Assert
    words = (
        "Open|Addressed|Resolved|Resolve|Reopen|Reply|ticket|paper|Concern|Agent|since"
    )
    assert re.findall(rf"\b(?:{words})\b", body.split("<script", 1)[0]) == []


# EOF
