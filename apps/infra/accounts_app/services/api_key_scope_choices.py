"""The scopes a person may give a key in Settings > API keys, from one source.

The page's checkboxes and the server-side allowlist are both read from
:func:`scope_groups`, which derives them from the admitted-operation
catalogue (``public_app.services.api_catalog.catalog()``, the same source
/llms.txt and the hosted MCP tool list use). A newly admitted operation's
scope therefore becomes selectable, and accepted, without an edit here, and
the page can never offer a scope the server refuses.

Besides the catalogue there are only the account-wide grants ``*:read``
(the default) and ``*`` (full access), and the operator-only legacy ``mcp``
grant (``api_scopes._OPERATOR_ONLY``), which is offered to and accepted from
staff only.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from apps.infra.accounts_app.services.api_scopes import DEFAULT_SCOPES

#: Full access: every permission, offered last and never preselected.
FULL_ACCESS = "*"
#: Operator-only grants, offered to and accepted from staff only.
STAFF_SCOPES = ("mcp",)


@dataclass(frozen=True)
class ScopeChoice:
    """One checkbox: the scope string, its label and what it unlocks."""

    scope: str
    label: str
    detail: str = ""
    checked: bool = False


@dataclass(frozen=True)
class ScopeGroup:
    """The checkboxes of one package (or the account-wide ones)."""

    title: str
    choices: tuple


def _resource_label(resource: str) -> str:
    # Catalogue resource names are kebab-case API identifiers; the noun is
    # translated where the catalogue has one, else shown in plain English.
    return pgettext("API resource", resource.replace("-", " "))


def _choice_label(resource: str, access: str) -> str:
    noun = _resource_label(resource)
    if access == "write":
        return _("Create and edit %(resource)s") % {"resource": noun}
    return _("Read %(resource)s") % {"resource": noun}


def _package_choices(section: dict) -> tuple:
    """One choice per distinct scope of a package's non-public operations."""
    summaries: dict = {}
    for entry in section["operations"]:
        if entry["auth"]["public"]:
            continue
        summaries.setdefault(entry["auth"]["scope"], []).append(entry["summary"])
    choices = []
    for scope, ops in summaries.items():
        _package, resource, access = scope.split(":")
        choices.append(
            ScopeChoice(scope, _choice_label(resource, access), "; ".join(ops))
        )
    # Reads before writes, each by resource, so a pair sits together.
    return tuple(sorted(choices, key=lambda c: (c.scope.split(":")[1], c.scope)))


def scope_groups(user) -> list:
    """Every scope ``user`` may give a key, grouped for the settings page."""
    from apps.infra.public_app.services import api_catalog

    account_wide = [
        ScopeChoice(
            DEFAULT_SCOPES[0], _("Read everything you can see (default)"), checked=True
        ),
    ]
    if getattr(user, "is_staff", False):
        account_wide.append(
            ScopeChoice(STAFF_SCOPES[0], _("Operator host MCP (staff only)"))
        )
    account_wide.append(
        ScopeChoice(
            FULL_ACCESS, _("Full access (every permission; use only for trusted tools)")
        )
    )
    groups = [ScopeGroup(_("Whole account"), tuple(account_wide))]
    for section in api_catalog.packages():
        choices = _package_choices(section)
        if choices:
            groups.append(ScopeGroup(section["title"], choices))
    return groups


def allowed_scopes(user) -> set:
    """The scopes the server accepts from ``user``: exactly the page's."""
    return {c.scope for group in scope_groups(user) for c in group.choices}


__all__ = [
    "FULL_ACCESS",
    "STAFF_SCOPES",
    "ScopeChoice",
    "ScopeGroup",
    "allowed_scopes",
    "scope_groups",
]


# EOF
