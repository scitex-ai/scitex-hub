"""Review tab pages: submit, open a ticket, reply, and the Human badge."""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import Client, TestCase

from apps.infra.project_app.models import Project, ProjectMembership
from tests.apps.project_app.services.test_review_tickets import make_paper

PASSWORD = "TestPass123!"  # pragma: allowlist secret


class ReviewPagesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="pg-owner", password=PASSWORD)
        cls.member = User.objects.create_user(username="pg-member", password=PASSWORD)
        cls.stranger = User.objects.create_user(
            username="pg-stranger", password=PASSWORD
        )

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rv-page-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        make_paper(self.dir)
        self.project = Project.objects.create(
            name="paper",
            slug="paper",
            owner=self.owner,
            visibility="private",
            local_path=str(self.dir),
        )
        ProjectMembership.objects.create(
            project=self.project, user=self.member, permission_level="comment"
        )
        self.url = "/pg-owner/paper/review/"

    def _as(self, user):
        client = Client()
        client.force_login(user)
        return client

    def test_owner_submits_then_member_opens_a_claim_ticket(self):
        # Arrange
        self._as(self.owner).post(
            self.url, {"action": "submit", "note": "Please check"}
        )
        member = self._as(self.member)
        # Act
        opened = member.post(
            self.url,
            {
                "action": "open",
                "type": "concern",
                "claim": "memory",
                "title": "Memory peak looks low",
                "body": "Was swap counted?",
            },
        )
        page = member.get(opened["Location"])
        # Assert
        assert (
            opened.status_code,
            opened["Location"],
            b"Claim memory" in page.content,
            b"Human" in page.content,
        ) == (302, "/pg-owner/paper/review/2/", True, True)

    def _ticket_page(self, body, reply=""):
        """The page of a new ticket with ``body``, and ``reply`` under it."""
        self._as(self.owner).post(self.url, {"action": "submit"})
        member = self._as(self.member)
        ticket = {"action": "open", "type": "concern", "title": "t", "body": body}
        where = member.post(self.url, ticket)["Location"]
        if reply:
            member.post(where, {"body": reply})
        return member.get(where).content.decode()

    def test_a_ticket_and_its_replies_show_their_markdown_formatted(self):
        # Arrange
        body, reply = "## Claim\n\n> 51 of 51\n\n- Table 1", "**Changed**"
        # Act
        page = self._ticket_page(body, reply)
        # Assert
        assert (
            ">Claim</h2>" in page,
            "<blockquote>" in page,
            "<li>Table 1</li>" in page,
            "<strong>Changed</strong>" in page,
        ) == (True, True, True, True)

    def test_a_numbered_list_after_a_bulleted_one_keeps_its_numbers(self):
        # Arrange
        body = "- Table 1\n\n1. Run it"
        # Act
        page = self._ticket_page(body)
        # Assert
        assert re.search(r"<ol>\s*<li>Run it</li>\s*</ol>", page)

    def test_a_ticket_cannot_bring_active_html_into_the_page(self):
        # Arrange
        body = (
            "<img src=x onerror=boom()> <script>boom()</script> [x](javascript:boom())"
        )
        # Act
        page = self._ticket_page(body)
        # Assert
        assert "boom()" not in page

    def test_a_ticket_page_needs_a_login(self):
        # Arrange
        self._ticket_page("text")
        # Act
        response = Client().get(self.url + "2/")
        # Assert
        assert (response.status_code, "/login" in response["Location"]) == (302, True)

    def test_the_list_shows_the_new_ticket_form_only_when_open(self):
        # Arrange
        member = self._as(self.member)
        before = member.get(self.url)
        self._as(self.owner).post(self.url, {"action": "submit"})
        # Act
        after = member.get(self.url)
        # Assert
        assert (
            b"not open for review yet" in before.content,
            b"New ticket" in after.content,
            b"Whole paper" in after.content,
        ) == (True, True, True)

    def test_the_list_shows_the_tickets_in_the_order_they_were_opened(self):
        # Arrange
        owner = self._as(self.owner)
        owner.post(self.url, {"action": "submit"})
        for title in ("First finding", "Second finding", "Third finding"):
            owner.post(
                self.url,
                {"action": "open", "type": "concern", "title": title, "body": "x"},
            )
        # Act
        page = owner.get(self.url).content.decode()
        # Assert
        assert re.findall(r"(\w+) finding</a>", page) == ["First", "Second", "Third"]

    def test_the_date_of_the_review_reads_the_same_in_every_language(self):
        # Arrange
        owner = self._as(self.owner)
        owner.post(self.url, {"action": "submit"})
        # Act
        page = owner.get(self.url, headers={"accept-language": "ja"}).content.decode()
        # Assert
        assert re.search(r">since \d{4}-\d\d-\d\d<", page)

    def test_a_stranger_gets_404_on_a_private_paper(self):
        # Arrange
        stranger = self._as(self.stranger)
        # Act
        response = stranger.get(self.url)
        # Assert
        assert response.status_code == 404

    def test_a_reply_appears_in_the_thread(self):
        # Arrange
        self._as(self.owner).post(self.url, {"action": "submit"})
        member = self._as(self.member)
        member.post(
            self.url,
            {"action": "open", "type": "question", "title": "Why?", "body": "Details"},
        )
        detail = "/pg-owner/paper/review/2/"
        # Act
        self._as(self.owner).post(detail, {"body": "Because of the seed."})
        page = member.get(detail)
        # Assert
        assert b"Because of the seed." in page.content


# EOF
