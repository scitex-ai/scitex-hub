"""/api/v1/hub/{submissions,reviews,review-replies} over real HTTP: an agent reviews."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import Client, TestCase

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.project_app.models import Project, ProjectMembership
from tests.apps.project_app.services.test_review_tickets import make_paper

PASSWORD = "TestPass123!"  # pragma: allowlist secret
SCOPES = ["hub:submissions:write", "hub:reviews:write", "hub:review-replies:write"]


def _auth(raw):
    return {"HTTP_AUTHORIZATION": f"Bearer {raw}"}


class HubReviewsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="api-rv-owner", password=PASSWORD)
        cls.bot = User.objects.create_user(username="api-rv-bot", password=PASSWORD)
        cls.stranger = User.objects.create_user(
            username="api-rv-stranger", password=PASSWORD
        )

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rv-api-"))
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
            project=self.project, user=self.bot, permission_level="comment"
        )
        self.client = Client()
        _r, self.owner_key = APIKey.create_key(self.owner, "laptop", scopes=SCOPES)
        _r, self.bot_key = APIKey.create_key(self.bot, "claude-reviewer", scopes=SCOPES)
        _r, self.stranger_key = APIKey.create_key(self.stranger, "s", scopes=["*"])
        self.n = 0

    def _post(self, url, data, raw):
        self.n += 1
        return self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=f"k-{self.n}",
            **_auth(raw),
        )

    def _submit_and_open(self):
        self._post(
            "/api/v1/hub/submissions",
            {"project": "api-rv-owner~paper", "note": "Check the numbers"},
            self.owner_key,
        )
        return self._post(
            "/api/v1/hub/reviews",
            {
                "project": "api-rv-owner~paper",
                "title": "Throughput reproduced",
                "body": "Re-ran the benchmark; matches within 2%.",
                "type": "reproduced",
                "claim": "throughput",
            },
            self.bot_key,
        )

    def test_an_agent_finds_a_submission_and_opens_a_claim_ticket(self):
        # Arrange
        created = self._submit_and_open()
        # Act
        found = self.client.get("/api/v1/hub/submissions", **_auth(self.bot_key)).json()
        data = created.json()["data"]
        # Assert
        assert (
            created.status_code,
            [s["project"] for s in found["data"]],
            data["id"],
            data["claim"],
            data["type"],
            data["author"],
        ) == (
            201,
            ["api-rv-owner/paper"],
            "api-rv-owner~paper~2",
            "throughput",
            "reproduced",
            {"username": "api-rv-bot", "kind": "agent", "key": "claude-reviewer"},
        )

    def test_the_author_replies_with_a_commit_and_the_reviewer_resolves(self):
        # Arrange
        review_id = self._submit_and_open().json()["data"]["id"]
        # Act
        replied = self._post(
            "/api/v1/hub/review-replies",
            {"review": review_id, "body": "Thanks", "commit": self.sha[:10]},
            self.owner_key,
        ).json()["data"]
        self.n += 1
        resolved = self.client.generic(
            "PATCH",
            f"/api/v1/hub/reviews/{review_id}",
            json.dumps({"status": "resolved"}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=f"k-{self.n}",
            **_auth(self.bot_key),
        ).json()["data"]
        # Assert
        assert (
            replied["status"],
            replied["thread"][0]["commit"],
            replied["thread"][0]["author"]["kind"],
            resolved["status"],
        ) == ("addressed", self.sha, "agent", "resolved")

    def test_a_stranger_gets_404_and_a_listing_filters_by_claim(self):
        # Arrange
        self._submit_and_open()
        # Act
        hidden = self.client.get(
            "/api/v1/hub/reviews?project=api-rv-owner~paper", **_auth(self.stranger_key)
        )
        on_claim = self.client.get(
            "/api/v1/hub/reviews?project=api-rv-owner~paper&claim=throughput",
            **_auth(self.bot_key),
        ).json()["data"]
        off_claim = self.client.get(
            "/api/v1/hub/reviews?project=api-rv-owner~paper&claim=memory",
            **_auth(self.bot_key),
        ).json()["data"]
        # Assert
        assert (hidden.status_code, len(on_claim), len(off_claim)) == (404, 1, 0)

    def test_an_unknown_claim_is_a_problem_not_a_ticket(self):
        # Arrange
        self._post(
            "/api/v1/hub/submissions", {"project": "api-rv-owner~paper"}, self.owner_key
        )
        # Act
        response = self._post(
            "/api/v1/hub/reviews",
            {
                "project": "api-rv-owner~paper",
                "title": "t",
                "body": "b",
                "type": "concern",
                "claim": "no-such-claim",
            },
            self.bot_key,
        )
        # Assert
        assert (response.status_code, response.json()["code"]) == (
            400,
            "hub.unknown_claim",
        )

    def test_only_the_owner_withdraws_a_submission(self):
        # Arrange
        self._post(
            "/api/v1/hub/submissions", {"project": "api-rv-owner~paper"}, self.owner_key
        )
        # Act
        by_bot = self._post(
            "/api/v1/hub/submissions/api-rv-owner~paper/close", {}, self.bot_key
        )
        by_owner = self._post(
            "/api/v1/hub/submissions/api-rv-owner~paper/close", {}, self.owner_key
        )
        # Assert
        assert (
            by_bot.status_code,
            by_owner.status_code,
            by_owner.json()["data"]["open"],
        ) == (
            403,
            200,
            False,
        )


# EOF
