"""Guest access: invite an outside person to ONE project.

The design, in one place (card hub-guest-access-20261212):

* **Identity.** A guest signs in with an ordinary, individually verified
  account. A person who has no account creates one through the hub's normal
  signup + email verification; that account is marked ``account_type=guest``
  (``UserProfile``) and gets no workspace, Gitea or Linux account. Nothing in a
  URL ever grants access by itself.
* **Access.** Accepting an invite creates an ordinary ``ProjectMembership``
  (viewer = read, commenter = comment, editor = write) with ``expires_at``. Every existing check
  (``Project.can_view``/``can_edit``, ``is_project_member``) ignores an expired
  row, and :func:`expire_due_access` deletes it.
* **Least authority.** :func:`guest_request_decision` is a fail-closed
  allowlist evaluated by ``GuestAccessMiddleware`` for every request a guest
  account makes: its own account pages, the guest pages, public pages, and the
  pages of the projects it was invited to: reading (viewer), also writing
  comments and reviews (commenter), or also changing files (editor).
  Everything else -- compute, billing, API keys, SSH, terminal, agents,
  Jupyter, project creation or copying, other projects, the ``/api/`` surface
  -- is refused. WebSockets are refused outright (``GuestWebsocketGuard``).
* **Invite token.** Single-use, stored only as a SHA-256 digest, expires after
  the days the owner chose, and every token lookup is rate limited per
  client address.
* **Audit.** Every lifecycle step and every request a guest makes is written to
  ``GuestAccessEvent``.
"""

from ._gate import (
    ACCOUNT_ROUTES,
    PROJECT_EDIT_ROUTES,
    PROJECT_READ_ROUTES,
    Decision,
    guest_request_decision,
)
from ._lifecycle import (
    TOKEN_LOOKUP_WINDOW_SECONDS,
    TOKEN_LOOKUPS_PER_WINDOW,
    GuestAccessError,
    accept_invite,
    audit,
    create_invite,
    expire_due_access,
    find_invite,
    is_guest,
    revoke_invite,
    token_lookup_allowed,
)

__all__ = [
    "ACCOUNT_ROUTES",
    "PROJECT_EDIT_ROUTES",
    "PROJECT_READ_ROUTES",
    "TOKEN_LOOKUPS_PER_WINDOW",
    "TOKEN_LOOKUP_WINDOW_SECONDS",
    "Decision",
    "GuestAccessError",
    "accept_invite",
    "audit",
    "create_invite",
    "expire_due_access",
    "find_invite",
    "guest_request_decision",
    "is_guest",
    "revoke_invite",
    "token_lookup_allowed",
]
