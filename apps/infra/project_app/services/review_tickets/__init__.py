"""Open review tickets on a project's Live Paper (Agentic Journal v0).

A *submission* opens a project to review; a *review ticket* is one finding,
question or reproduction report by anyone who can see the project, human or
agent. Both are ordinary project issues (``project_app.Issue``), so the
issue pages keep working and no table is added:

* submission  = an issue labelled ``Submission`` opened by the owner;
  open = the project accepts reviews, closed = withdrawn.
* ticket      = an issue labelled ``Review`` + a type label + ``Agent`` or
  ``Human``. Its journal data (type, claim, who posted it and how) lives in
  the ``metadata["review"]`` of its ``created`` event, written only here.
* status      = open (issue open), addressed (open + label ``Addressed``),
  resolved (issue closed).
* reply       = an ``IssueComment``; how it was posted and the commit it
  links are the ``metadata["review_reply"]`` of a ``referenced`` event.

"Agent" means the request was authenticated with an API key: software
posting with that account's key. A browser session is "Human". Provenance
is never read from user text.

Every function takes plain values (no request object), so the web views,
the /api/v1/hub/ handlers and the tests share one set of rules.
"""

from __future__ import annotations

from ._claims import claims_of
from ._common import (
    ADDRESSED,
    AGENT,
    HUMAN,
    REVIEW,
    STATUSES,
    SUBMISSION,
    TYPES,
    VIAS,
    Poster,
    ReviewError,
    open_submission,
    status_of,
)
from ._describe import describe, describe_submission, thread, ticket_id
from ._submissions import submit, withdraw
from ._tickets import (
    get_ticket,
    list_tickets,
    open_ticket,
    reply,
    set_status,
    ticket_queryset,
)

__all__ = [
    "ADDRESSED",
    "AGENT",
    "HUMAN",
    "REVIEW",
    "STATUSES",
    "SUBMISSION",
    "TYPES",
    "VIAS",
    "Poster",
    "ReviewError",
    "claims_of",
    "describe",
    "describe_submission",
    "get_ticket",
    "list_tickets",
    "open_submission",
    "open_ticket",
    "reply",
    "set_status",
    "status_of",
    "submit",
    "thread",
    "ticket_id",
    "ticket_queryset",
    "withdraw",
]

# EOF
