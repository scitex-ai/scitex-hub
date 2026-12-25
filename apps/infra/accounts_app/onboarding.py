#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""First-login project choice — the user picks the project, never the code.

Card: hub-first-login-project-workspace-onboarding-20260917.
SSOT: docs/product/PRIVATE_BETA_LOGIN_TO_WOW.md §3 ("The primary action is
**Create project**… The sample exists only after explicit selection") and the
non-negotiable rule "Real users never receive a silently created or selected
example project."

Why this module exists rather than a flag at each call site: two places used to
manufacture a choice — ``accounts_app.signals`` adopted the dotfiles/oldest
project on user creation and on every login, and
``UserProfile.get_active_project()`` picked and persisted the first owned
project on read. A single pure rule keeps the answer identical everywhere:
**no explicit choice means no active project.** A user who has chosen nothing
gets the first-login welcome, not somebody else's idea of their project.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Union

from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _

# Stable keys — addressable by tests, JS and the video pipeline. Never
# translated; the label is what a human reads.
CREATE_PROJECT = "create-project"
IMPORT_PROJECT_OR_FILES = "import-project"
GUIDED_SAMPLE = "guided-sample"


@dataclass(frozen=True)
class FirstLoginAction:
    """One explicit choice on the first-login welcome."""

    key: str
    label: Union[str, Promise]
    is_primary: bool = False
    #: Nothing may run before the user clicks it — the guided sample in
    #: particular must never be created by page load.
    is_preselected: bool = False


ACTIONS: tuple[FirstLoginAction, ...] = (
    FirstLoginAction(CREATE_PROJECT, _("Create project"), is_primary=True),
    FirstLoginAction(IMPORT_PROJECT_OR_FILES, _("Import a project")),
    FirstLoginAction(GUIDED_SAMPLE, _("Try a sample project")),
)


def first_login_actions() -> tuple[FirstLoginAction, ...]:
    """The three explicit choices, in order, with at most one primary."""
    return ACTIONS


def needs_project_choice(*, has_explicit_choice: bool) -> bool:
    """Whether the workspace must ask before it can show a project.

    True when the user has never chosen one. Note the deliberate asymmetry:
    an empty workspace is a question to ask, not a gap to fill in.
    """
    return not has_explicit_choice


def profile_has_explicit_choice(profile) -> bool:
    """Whether ``profile`` records a project the user actually chose.

    Reading the stored id (not the related object) keeps this callable from
    templates and cheap enough to run on every page: it triggers no query.
    """
    return bool(getattr(profile, "last_active_repository_id", None))


def resolve_active_project(projects: Iterable, chosen_project_id: Optional[int] = None):
    """Return the project to show, or ``None`` when the user has not chosen.

    ``projects`` is whatever the caller already loaded (the profile-owned set).
    An explicit choice wins; a choice the user does not own is ignored rather
    than silently replaced. With no choice — or no match — the answer is
    ``None``: the caller then asks instead of guessing, so a dotfiles or
    example project can never become active on its own.
    """
    if chosen_project_id is None:
        return None
    for project in projects:
        if getattr(project, "pk", None) == chosen_project_id:
            return project
    return None


#: `/new/` is the canonical, already-shipped project-creation page, and it is a
#: TABBED page that includes the import-from-Git/files tab. The welcome links to
#: the real destination instead of re-implementing creation.
_CREATE_PROJECT_URL_NAME = "project_create"


def _enforced_storage_gb(profile=None) -> int:
    """The storage quota the Hub ENFORCES for this account (spend gate), not a constant.

    The welcome used to say 32 GB (the paid plans' catalog figure) while the
    spend page showed the Free plan's catalog figure and the gate enforced a
    third number from config/settings/quotas.py (journey audit 2026-11-29,
    #1275). The enforced quota is the one that is true for this account.
    """
    # One number everywhere: the plan story's storage allowance IS the enforced
    # quota (apps.infra.public_app.plan_facts, settings.CLOUD_PLAN).
    from apps.infra.public_app.plan_facts import free_storage_gb

    return free_storage_gb(getattr(profile, "user", None))


def _storage_tier(profile=None) -> str:
    """The tier of the account's included storage, from the pricing catalog.

    Storage is named by its TIER (Hot / Warm / Cool / Cold, the public rate
    card's vocabulary), never by the device or host behind it: users never see
    internal machine names (operator onboarding review, 2026-12-05).
    """
    from apps.infra.spend_app.services.catalog import (
        FREE_PLAN_ID,
        plan_id_for,
        plan_terms,
    )

    user = getattr(profile, "user", None)
    plan_id = plan_id_for(user) if user is not None else FREE_PLAN_ID
    return plan_terms(plan_id).storage_tier


def _url_or_empty(name: str) -> str:
    """Reverse ``name``, or "" when the route is not present in this deploy."""
    from django.urls import NoReverseMatch, reverse

    try:
        return reverse(name)
    except NoReverseMatch:
        return ""


def first_login_context(profile=None) -> dict:
    """Template context for the first-login welcome.

    Kept next to the rule so the surface and the decision cannot disagree about
    what "no project chosen" means.
    """
    create_url = _url_or_empty(_CREATE_PROJECT_URL_NAME)
    entries = []
    for action in ACTIONS:
        if action.key in (CREATE_PROJECT, IMPORT_PROJECT_OR_FILES):
            # `/new/` is the unified tabbed creation page and includes the
            # import tab, so both choices point at the shipped destination
            # rather than re-implementing creation here.
            entries.append(
                {
                    "key": action.key,
                    "label": action.label,
                    "is_primary": action.is_primary,
                    "is_preselected": action.is_preselected,
                    # The import choice opens /new/ on its import tab.
                    "url": (
                        f"{create_url}?type=import"
                        if create_url and action.key == IMPORT_PROJECT_OR_FILES
                        else create_url
                    ),
                    "available": bool(create_url),
                }
            )
        else:
            # No guided-sample provisioning service exists in the Hub yet (the
            # visitor demo seeder referenced by migrations 0014/0040 is gone).
            # Rendered as an explicit, honest unavailable state rather than a
            # control that silently does nothing.
            entries.append(
                {
                    "key": action.key,
                    "label": action.label,
                    "is_primary": action.is_primary,
                    "is_preselected": action.is_preselected,
                    "url": "",
                    "available": False,
                }
            )
    return {
        "actions": entries,
        "storage_tier": _storage_tier(profile),
        "workspace_gb": _enforced_storage_gb(profile),
        "active_project": None,
    }


# EOF
