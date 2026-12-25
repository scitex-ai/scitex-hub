"""The scopes a person may give a key in Settings > API keys, from one source.

The page's checkboxes and the server-side allowlist are both read from
:func:`scope_groups`, which derives them from the admitted-operation
catalogue (``public_app.services.api_catalog.catalog()``, the same source
/llms.txt and the hosted MCP tool list use). A newly admitted operation's
scope therefore becomes selectable, and accepted, without an edit here, and
the page can never offer a scope the server refuses.

Above the single permissions the page offers three ready ones
(:func:`access_choices`): read only (the default, ``*:read``), an assistant
that works in the user's projects, and everything (``*``). Besides these and
the catalogue there is only the operator-only legacy ``mcp`` grant
(``api_scopes._OPERATOR_ONLY``), offered to and accepted from staff only.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from apps.infra.accounts_app.services.api_scopes import DEFAULT_SCOPES

#: Full access: every permission, offered last and never preselected.
FULL_ACCESS = "*"
#: What an assistant changes in the user's projects, besides reading all. Named
#: one by one on purpose: a new operation does not widen the keys people give
#: to a program. Left out: what has a price or runs long (compiles, jobs, web searches),
#: what others see (comments, reviews), and the account itself (keys, limits). Who can
#: see a project, and a file's grade, need full access besides (``hub_api._full_rights``).
ASSISTANT_WRITES = (
    "hub:projects:write",
    "hub:files:write",
    "hub:uploads:write",
    "hub:start-overs:write",
    "clew:claims:write",
    "dataset:project-datasets:write",
    "scholar:bibtex-entries:write",
)
#: The form's value for "the single permissions I ticked".
SINGLE = "single"
#: Operator-only grants, offered to and accepted from staff only.
STAFF_SCOPES = ("mcp",)


@dataclass(frozen=True)
class ScopeChoice:
    """One checkbox: the scope string, its label and what it unlocks."""

    scope: str
    label: str
    detail: str = ""
    checked: bool = False
    #: What a person should know before giving it, shown below the label.
    note: str = ""


@dataclass(frozen=True)
class AccessChoice:
    """One of the ready choices: a radio button, and the scopes it stands for."""

    id: str
    label: str
    detail: str
    scopes: tuple
    checked: bool = False


class UnknownScopes(ValueError):
    """The form named permissions this user cannot give."""


@dataclass(frozen=True)
class ScopeGroup:
    """The checkboxes of one package (or the account-wide ones)."""

    title: str
    choices: tuple


#: Resources whose name in the API says nothing to a person. Translated like
#: the others: context "API resource".
_PLAIN = {
    "artifact-openers": "apps that open a file",
    "assistant-months": "monthly AI use",
    "bibtex-entries": "completed BibTeX entries",
    "cache-entries": "downloaded dataset copies",
    "docks": "the list of APIs on this site",
    "image-versions": "versions of the workspace",
    "push-subscriptions": "devices that get notices",
    "spend-caps": "the monthly spending limit",
    "start-overs": "what starting a project over put aside",
    "tokens": "API keys",
    "tests": "statistical tests",
}


def _resource_label(resource: str) -> str:
    # Catalogue resource names are kebab-case API identifiers; the noun is
    # translated where the catalogue has one, else shown in plain English.
    plain = _PLAIN.get(resource) or resource.replace("-", " ")
    return pgettext("API resource", plain)


def _choice_label(resource: str, access: str) -> str:
    noun = _resource_label(resource)
    if access == "write":
        return _("Create and edit %(resource)s") % {"resource": noun}
    return _("Read %(resource)s") % {"resource": noun}


def _note(scope: str) -> str:
    if scope == "hub:projects:write":
        return _(
            "Files put into a public project are public at once. Making a project "
            "public needs “Everything”."
        )
    if scope in ("hub:files:write", "hub:uploads:write"):
        return _("Files put into a public project are public at once.")
    return ""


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
            ScopeChoice(
                scope,
                _choice_label(resource, access),
                "; ".join(ops),
                note=_note(scope),
            )
        )
    # Reads before writes, each by resource, so a pair sits together.
    return tuple(sorted(choices, key=lambda c: (c.scope.split(":")[1], c.scope)))


def scope_groups(user) -> list:
    """The single permissions ``user`` may give a key, by package."""
    from apps.infra.public_app.services import api_catalog

    groups = []
    if getattr(user, "is_staff", False):
        host = ScopeChoice(STAFF_SCOPES[0], _("Operator host MCP (staff only)"))
        groups.append(ScopeGroup(_("Whole account"), (host,)))
    for section in api_catalog.packages(user):
        choices = _package_choices(section)
        if choices:
            groups.append(ScopeGroup(section["title"], choices))
    return groups


def _assistant_in_words() -> str:
    from apps.infra.spend_app.credits import in_words

    if in_words.approved():
        return str(in_words.ASSISTANT_KEY)
    return _(
        "Reads everything you can see, and works in your projects: creates, "
        "changes and deletes projects and files, and registers results. "
        "Nothing in your account."
    )


def access_choices(user) -> list:
    """The ready choices, the usual one first."""
    offered = {c.scope for group in scope_groups(user) for c in group.choices}
    writes = tuple(scope for scope in ASSISTANT_WRITES if scope in offered)
    return [
        AccessChoice(
            "read",
            _("Read only"),
            _("Reads everything you can see. Changes nothing."),
            DEFAULT_SCOPES,
            checked=True,
        ),
        AccessChoice(
            "assistant",
            _("Assistant"),
            _assistant_in_words(),
            (*DEFAULT_SCOPES, *writes),
        ),
        AccessChoice(
            "everything",
            _("Everything"),
            _(
                "All that you can do yourself, also with money, API keys and your "
                "account. Only for a program you trust fully."
            ),
            (FULL_ACCESS,),
        ),
    ]


def allowed_scopes(user) -> set:
    """The scopes the server accepts from ``user``: exactly the page's."""
    single = {c.scope for group in scope_groups(user) for c in group.choices}
    return single.union(*(choice.scopes for choice in access_choices(user)))


def chosen_scopes(user, access: str, ticked) -> list:
    """The scopes the form asked for; :class:`UnknownScopes` when not offered.

    A ready choice stands for its scopes, whatever was ticked below it. Without
    one (a program that posts the form) the ticked permissions count.
    """
    for choice in access_choices(user):
        if choice.id == access:
            return list(choice.scopes)
    if access not in ("", SINGLE):
        raise UnknownScopes(access)
    allowed = allowed_scopes(user)
    unknown = [scope for scope in ticked if scope not in allowed]
    if unknown:
        raise UnknownScopes(", ".join(unknown))
    return list(ticked)


def access_label(user, scopes) -> str:
    """The name of the ready choice a key was made with, or ``""``."""
    for choice in access_choices(user):
        if set(choice.scopes) == set(scopes or ()):
            return choice.label
    return ""


__all__ = [
    "ASSISTANT_WRITES",
    "AccessChoice",
    "FULL_ACCESS",
    "SINGLE",
    "STAFF_SCOPES",
    "ScopeChoice",
    "ScopeGroup",
    "UnknownScopes",
    "access_choices",
    "access_label",
    "allowed_scopes",
    "chosen_scopes",
    "scope_groups",
]


# EOF
