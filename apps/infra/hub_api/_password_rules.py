"""``hub/password-rules``: password generation rules over /api/v1/hub/password-rules.

* ``GET /api/v1/hub/password-rules`` — the rule set and reference code (public)

For a program or an agent that wants to generate on its own machine, so that
no password crosses a network. This operation returns PARAMETERS ONLY: the
alphabets, the defaults and limits, and a JavaScript and a Python reference
implementation as text. It never returns a password; its answer is the same
for every call (``tests/apps/hub_api/test_password_rules.py``).

The other two surfaces are named in each row: ``page_url`` (generates in the
browser) and ``generate_url`` (``POST``; generates on the server, see
``_passwords.py``). All three read the rule set from ``scitex_security.password``
(the page through the view), so they always agree.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiPage
from scitex_sdk.app.api_ops import ApiOperation

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "password-rules",
        "list",
        f"{_H}:list_password_rules",
        summary=(
            "Password generation rules and reference code, to generate on your "
            "own machine. Returns parameters only, never a password"
        ),
        paginated=True,
        default_limit=50,
        max_limit=200,
        public=True,
    ),
)


def rule_rows() -> list:
    """One row per rule set (today: ``default``)."""
    from scitex_security.password import rules, snippets

    from apps.workspace.tools_app.password import GENERATE_PATH, PAGE_PATH

    return [
        {
            "id": "default",
            "notice": (
                "Parameters only. Run the reference code on your own machine, "
                "open page_url (generates in the browser), or POST to "
                "generate_url (generates on the server; nothing is stored or "
                "logged)."
            ),
            "page_url": PAGE_PATH,
            "generate_url": GENERATE_PATH,
            **rules(),
            "snippets": snippets(),
        }
    ]


def list_password_rules(call) -> ApiPage:
    everything = rule_rows()
    page = everything[call.offset : call.offset + call.limit]
    return ApiPage(
        page,
        has_more=call.offset + len(page) < len(everything),
        total=len(everything),
    )
