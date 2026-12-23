"""Open review tickets on a project's Live Paper (Agentic Journal v0).

The review concepts and every rule (ticket types and statuses, who may open,
reply, address and resolve, claim anchoring, agent-vs-human attribution,
opening and withdrawing a submission) live in the leaf package
``scitex_agentic_journal.open_review``. The hub provides the screens and the
storage: ``HubReviewStore`` keeps everything in ordinary project issues, so
the issue pages keep working and no table is added:

* submission  = an issue labelled ``Submission`` opened by the owner;
  open = the project accepts reviews, closed = withdrawn.
* ticket      = an issue labelled ``Review`` + a type label + ``Agent`` or
  ``Human``; its journal data is the ``metadata["review"]`` of its
  ``created`` event.
* status      = open (issue open), addressed (open + label ``Addressed``),
  resolved (issue closed).
* reply       = an ``IssueComment``; how it was posted and the commit it
  links are the ``metadata["review_reply"]`` of a ``referenced`` event.

"Agent" means the request was authenticated with an API key: software
posting with that account's key. A browser session is "Human". Provenance
is never read from user text.

Every function takes plain values (no request object), so the web views,
the /api/v1/hub/ handlers and the tests share one set of rules. The hub
states the contract version it was written for (``CONTRACT``) and checks it
at startup (``ProjectAppConfig.ready``).
"""

from __future__ import annotations

from scitex_agentic_journal import open_review as _aj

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
    via_of,
    viewer_of,
)
from ._describe import describe, describe_submission, status_of, thread, ticket_id
from ._store import HubReviewStore
from ._submissions import open_submission, submit, withdraw
from ._tickets import (
    get_ticket,
    is_ticket,
    list_tickets,
    may_settle,
    open_ticket,
    reply,
    set_status,
    ticket_queryset,
)

#: The open-review contract (``scitex_agentic_journal.open_review``) this hub
#: code was written for.
CONTRACT = "2.0"
#: Also accepted until scitex-agentic-journal 0.5.0 is required: there the
#: paper's authors may still resolve a ticket.
CONTRACT_BEFORE = "1.0"


def check_contract() -> str:
    """Fail loudly if the installed leaf offers neither known contract."""
    try:
        return _aj.check_contract(CONTRACT)
    except _aj.ContractMismatch:
        return _aj.check_contract(CONTRACT_BEFORE)


__all__ = [
    "ADDRESSED",
    "AGENT",
    "CONTRACT",
    "HUMAN",
    "REVIEW",
    "STATUSES",
    "SUBMISSION",
    "TYPES",
    "VIAS",
    "HubReviewStore",
    "Poster",
    "ReviewError",
    "check_contract",
    "claims_of",
    "describe",
    "describe_submission",
    "get_ticket",
    "is_ticket",
    "list_tickets",
    "may_settle",
    "open_submission",
    "open_ticket",
    "reply",
    "set_status",
    "status_of",
    "submit",
    "thread",
    "ticket_id",
    "ticket_queryset",
    "via_of",
    "viewer_of",
    "withdraw",
]

# EOF
