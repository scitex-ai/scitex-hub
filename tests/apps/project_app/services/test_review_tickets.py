"""Review tickets (Agentic Journal v0): who may do what, claims, status, provenance."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TestCase

from apps.infra.project_app.models import Issue, Project, ProjectMembership
from apps.infra.project_app.services import review_tickets as rt

PASSWORD = "TestPass123!"  # pragma: allowlist secret


def make_paper(root: Path) -> str:
    """A project directory with a Live Paper claims.json and one git commit."""
    bundle = root / "data" / "live_paper" / "bundle"
    bundle.mkdir(parents=True)
    claims = {
        "claims": {
            "throughput": {"type": "value", "context": "Requests per second"},
            "memory": {"type": "value", "context": "Peak memory"},
        }
    }
    (bundle / "claims.json").write_text(json.dumps(claims), encoding="utf-8")
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.org",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.org",
        "PATH": "/usr/bin:/bin:/usr/local/bin",
    }
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=env)
    subprocess.run(
        ["git", "-C", str(root), "commit", "-q", "-m", "paper"], check=True, env=env
    )
    sha = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return sha


class ReviewTicketsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="rv-owner", password=PASSWORD)
        cls.member = User.objects.create_user(username="rv-member", password=PASSWORD)
        cls.stranger = User.objects.create_user(
            username="rv-stranger", password=PASSWORD
        )

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rv-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.sha = make_paper(self.dir)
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
        self.human = rt.Poster(user=self.member, via="human")
        self.agent = rt.Poster(user=self.member, via="agent", key_name="reviewer-bot")

    def _open(self, **kw):
        rt.submit(self.project, self.owner)
        args = {
            "title": "Is n large enough?",
            "body": "Why 3 runs?",
            "kind": "question",
        }
        args.update(kw)
        poster = args.pop("poster", self.human)
        return rt.open_ticket(self.project, poster, **args)

    def test_only_the_owner_submits_and_only_once(self):
        # Arrange
        refusals = []
        # Act
        for user in (self.member, self.owner, self.owner):
            try:
                rt.submit(self.project, user)
            except rt.ReviewError as exc:
                refusals.append(exc.code)
        # Assert
        assert (refusals, rt.open_submission(self.project) is not None) == (
            ["hub.owner_only", "hub.already_submitted"],
            True,
        )

    def test_no_ticket_before_submission(self):
        # Arrange
        code = None
        # Act
        try:
            rt.open_ticket(
                self.project, self.human, title="t", body="b", kind="question"
            )
        except rt.ReviewError as exc:
            code = exc.code
        # Assert
        assert code == "hub.not_open_for_review"

    def test_a_stranger_cannot_see_or_review_a_private_paper(self):
        # Arrange
        rt.submit(self.project, self.owner)
        status = None
        # Act
        try:
            rt.open_ticket(
                self.project,
                rt.Poster(user=self.stranger),
                title="t",
                body="b",
                kind="concern",
            )
        except rt.ReviewError as exc:
            status = exc.status
        # Assert
        assert status == 404

    def test_a_public_paper_takes_tickets_from_anyone_signed_in(self):
        # Arrange
        self.project.visibility = "public"
        self.project.save()
        rt.submit(self.project, self.owner)
        # Act
        issue = rt.open_ticket(
            self.project,
            rt.Poster(user=self.stranger),
            title="t",
            body="b",
            kind="suggestion",
        )
        # Assert
        assert rt.describe(issue)["author"]["username"] == "rv-stranger"

    def test_a_claim_ticket_is_tagged_and_unknown_claims_are_refused(self):
        # Arrange
        issue = self._open(claim="throughput")
        code = None
        # Act
        try:
            rt.open_ticket(
                self.project,
                self.human,
                title="t",
                body="b",
                kind="concern",
                claim="nope",
            )
        except rt.ReviewError as exc:
            code = exc.code
        data = rt.describe(issue)
        # Assert
        assert (data["claim"], data["title"].startswith("[throughput] "), code) == (
            "throughput",
            True,
            "hub.unknown_claim",
        )

    def test_agent_and_human_are_told_apart_with_the_key_name(self):
        # Arrange
        agent_ticket = self._open(poster=self.agent, kind="reproduced")
        human_ticket = rt.open_ticket(
            self.project, self.human, title="t", body="b", kind="question"
        )
        # Act
        agent = rt.describe(agent_ticket)["author"]
        human = rt.describe(human_ticket)["author"]
        labels = sorted(agent_ticket.labels.values_list("name", flat=True))
        # Assert
        assert (agent, human, labels) == (
            {"username": "rv-member", "kind": "agent", "key": "reviewer-bot"},
            {"username": "rv-member", "kind": "human", "key": None},
            ["Agent", "Reproduced", "Review"],
        )

    def test_an_author_commit_marks_addressed_and_is_linked(self):
        # Arrange
        issue = self._open()
        # Act
        rt.reply(issue, rt.Poster(user=self.owner), body="Fixed", commit=self.sha[:8])
        issue.refresh_from_db()
        reply = rt.thread(issue)[0]
        # Assert
        assert (rt.status_of(issue), reply["commit"], reply["commit_url"]) == (
            "addressed",
            self.sha,
            f"/rv-owner/paper/commit/{self.sha}/",
        )

    def test_a_commit_not_in_the_project_is_refused(self):
        # Arrange
        issue = self._open()
        code = None
        # Act
        try:
            rt.reply(issue, rt.Poster(user=self.owner), body="x", commit="deadbeef")
        except rt.ReviewError as exc:
            code = exc.code
        # Assert
        assert (code, issue.comments.count()) == ("hub.unknown_commit", 0)

    def test_a_reviewer_commit_reply_does_not_mark_addressed(self):
        # Arrange
        issue = self._open()
        # Act
        rt.reply(issue, self.human, body="Reproduced at", commit=self.sha)
        issue.refresh_from_db()
        # Assert
        assert rt.status_of(issue) == "open"

    def test_status_changes_follow_author_and_reviewer_rights(self):
        # Arrange
        issue = self._open()
        outcomes = []
        # Act
        for user, status in (
            (self.member, "addressed"),  # reviewer cannot mark addressed
            (self.owner, "addressed"),
            (self.stranger, "resolved"),  # cannot see the project
            (self.member, "resolved"),  # the ticket's author may resolve
            (self.owner, "open"),
        ):
            try:
                rt.set_status(issue, user, status, via="human")
                outcomes.append(rt.status_of(issue))
            except rt.ReviewError as exc:
                outcomes.append(exc.status)
        # Assert
        assert outcomes == [403, "addressed", 404, "resolved", "open"]

    def test_listing_filters_by_status_claim_and_type(self):
        # Arrange
        a = self._open(claim="memory", kind="concern")
        rt.open_ticket(self.project, self.human, title="t", body="b", kind="question")
        rt.set_status(a, self.owner, "resolved", via="human")
        # Act
        resolved = [t.number for t in rt.list_tickets(self.project, status="resolved")]
        on_memory = [t.number for t in rt.list_tickets(self.project, claim="memory")]
        questions = len(rt.list_tickets(self.project, kind="question"))
        # Assert
        assert (resolved, on_memory, questions) == ([a.number], [a.number], 1)

    def test_a_plain_issue_or_the_submission_is_not_a_ticket(self):
        # Arrange
        rt.submit(self.project, self.owner)
        Issue.objects.create(project=self.project, title="plain", author=self.owner)
        # Act
        tickets = rt.list_tickets(self.project)
        # Assert
        assert tickets == []

    def test_withdraw_keeps_tickets_and_stops_new_ones(self):
        # Arrange
        self._open()
        rt.withdraw(self.project, self.owner)
        code = None
        # Act
        try:
            rt.open_ticket(
                self.project, self.human, title="t", body="b", kind="question"
            )
        except rt.ReviewError as exc:
            code = exc.code
        # Assert
        assert (code, len(rt.list_tickets(self.project))) == (
            "hub.not_open_for_review",
            1,
        )

    def test_claims_are_read_from_the_bundle(self):
        # Arrange
        expected = {"throughput": "Requests per second", "memory": "Peak memory"}
        # Act
        claims = rt.claims_of(self.project)
        # Assert
        assert claims == expected


# EOF
