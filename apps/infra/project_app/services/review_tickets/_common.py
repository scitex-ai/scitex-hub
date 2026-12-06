"""Names, labels and small lookups shared by the review-ticket modules."""

from __future__ import annotations

from dataclasses import dataclass

from apps.infra.project_app.models import Issue, IssueLabel

SUBMISSION = "Submission"
REVIEW = "Review"
ADDRESSED = "Addressed"
AGENT = "Agent"
HUMAN = "Human"

#: API/type value -> label shown on the ticket.
TYPES = {
    "question": "Question",
    "concern": "Concern",
    "suggestion": "Suggestion",
    "reproduced": "Reproduced",
}
STATUSES = ("open", "addressed", "resolved")
VIAS = ("human", "agent")

TITLE_MAX = 200
BODY_MAX = 20000
CLAIM_MAX = 120

_COLORS = {
    SUBMISSION: "#1a2a40",
    REVIEW: "#506b7a",
    ADDRESSED: "#4a9b7e",
    AGENT: "#6c5ce7",
    HUMAN: "#2d7dd2",
    "Question": "#2d7dd2",
    "Concern": "#c0392b",
    "Suggestion": "#b8860b",
    "Reproduced": "#4a9b7e",
}
_DESCRIPTIONS = {
    SUBMISSION: "This project is open for review",
    REVIEW: "A review ticket",
    ADDRESSED: "The authors say this is addressed",
    AGENT: "Posted with an API key",
    HUMAN: "Posted from the website",
}


class ReviewError(Exception):
    """A refused journal action: ``status`` (HTTP), ``code`` and a message."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Poster:
    """Who posts and how: ``via`` is ``human`` (browser) or ``agent`` (API key)."""

    user: object
    via: str = "human"
    key_name: str = ""

    def as_metadata(self) -> dict:
        data = {"via": self.via, "user": self.user.username}
        if self.via == "agent" and self.key_name:
            data["key"] = self.key_name
        return data


def label(project, name: str) -> IssueLabel:
    """The project's label ``name``, created with the journal colour if absent."""
    row, _created = IssueLabel.objects.get_or_create(
        project=project,
        name=name,
        defaults={
            "color": _COLORS.get(name, "#506b7a"),
            "description": _DESCRIPTIONS.get(name, ""),
        },
    )
    return row


def has_label(issue, name: str) -> bool:
    return any(row.name == name for row in issue.labels.all())


def open_submission(project):
    """The project's open submission issue, or ``None``."""
    return (
        Issue.objects.filter(project=project, state="open", labels__name=SUBMISSION)
        .order_by("-created_at")
        .first()
    )


def review_meta(issue) -> dict | None:
    """The ``metadata["review"]`` this module wrote on the ticket's creation."""
    for event in issue.events.all():
        if event.event_type == "created" and isinstance(event.metadata, dict):
            review = event.metadata.get("review")
            if isinstance(review, dict):
                return review
    return None


def status_of(issue) -> str:
    if issue.state == "closed":
        return "resolved"
    return "addressed" if has_label(issue, ADDRESSED) else "open"


def clean_text(value, limit: int, field: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ReviewError(400, "api.invalid_parameter", f"{field} is required")
    if len(text) > limit:
        raise ReviewError(
            400, "api.invalid_parameter", f"{field} is longer than {limit} characters"
        )
    return text


def require_viewer(project, user) -> None:
    """Signed in and allowed to see the project; else the same 404 as absent."""
    if not getattr(user, "is_authenticated", False) or not project.can_view(user):
        raise ReviewError(404, "api.not_found", "not found")


# EOF
