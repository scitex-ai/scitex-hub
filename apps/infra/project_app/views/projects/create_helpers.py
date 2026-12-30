#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Creation Helper Functions

Utilities for project creation validation and initialization.
"""

import logging
import re
import uuid

from django.utils.html import format_html
from django.utils.text import slugify
from django.utils.translation import gettext as _

from ...models import Project

logger = logging.getLogger(__name__)

# The /new/ tabs that build a project on the Hub from a template or from
# nothing: tab -> (init_type, template_type), exactly what the tab's hidden
# fields post (TAB_CONFIG in create.html). "import" and "remote" are the other
# tabs; they need an outside repository or host. The view maps a failed POST
# back to its tab with this, and tests/apps/project_app/views/projects/
# test_create.py creates a project from every entry end to end.
LOCAL_CREATION_TABS = {
    "minimal": ("template", "minimal"),
    "full": ("template", "research"),
    "app": ("template", "app"),
    "blank": ("gitea", ""),
}

# Templates whose scaffold the template step writes into the fresh Gitea clone
# itself; the post_save clone must leave that clone untouched for them.
SCAFFOLD_TEMPLATES = ("minimal", "research")


def get_available_templates():
    """Get available project templates from scitex package (source of truth)."""
    try:
        from scitex.template import get_available_templates_info

        return get_available_templates_info()
    except ImportError:
        logger.warning("scitex.template not available, using empty template list")
        return []


def _dotted_workspace_tree(tree):
    """Spell the workspace root as it lands on disk.

    scitex-template's preview still draws ``scitex/`` while the clone writes
    ``.scitex/`` (the dotted layout scitex-writer publishes).
    """
    return re.sub(r"^([^\w.]*)scitex$", r"\1.scitex", tree, flags=re.MULTILINE)


def get_template_map():
    """Get templates as a dict keyed by id for direct lookup in templates."""
    templates = get_available_templates()
    template_map = {t["id"]: dict(t) for t in templates}
    minimal = template_map.get("minimal")
    if minimal and minimal.get("tree"):
        minimal["tree"] = _dotted_workspace_tree(minimal["tree"])
    return template_map


def validate_project_name(request, name):
    """
    Validate project name.

    Returns:
        tuple: (is_valid, error_message)
    """
    if not name:
        return False, _("Project name is required")

    is_valid, error_message = Project.validate_repository_name(name)
    if not is_valid:
        return False, error_message

    if Project.objects.filter(name=name, owner=request.user).exists():
        return (
            False,
            _(
                'You already have a project named "%(name)s". Please choose a different name.'
            )
            % {"name": name},
        )

    return True, None


def verify_gitea_availability(request, user, unique_slug):
    """
    Verify that repository doesn't already exist in Gitea.

    Returns:
        tuple: (is_available, error_message)
    """
    try:
        from apps.infra.gitea_app.api_client import GiteaAPIError, GiteaClient

        client = GiteaClient()

        try:
            existing_repo = client.get_repository(owner=user.username, repo=unique_slug)
            if existing_repo:
                error_msg = format_html(
                    _(
                        'Repository "{name}" already exists in Gitea. '
                        "This is likely an orphaned repository from a previous project. "
                        'Please visit your <a href="/{username}/settings/repositories/">'
                        "repository maintenance page</a> to clean it up."
                    ),
                    name=unique_slug,
                    username=user.username,
                )
                return False, error_msg
        except GiteaAPIError as e:
            # 404: it doesn't exist in Gitea - this is good. Anything else says nothing.
            if e.status_code != 404:
                raise

        return True, None

    except Exception as e:
        # Log warning but don't fail - Gitea might be temporarily unavailable
        logger.warning(f"Could not verify Gitea repository availability: {e}")
        return (
            True,
            _("Could not verify repository name with Gitea. Proceeding with caution."),
        )


def generate_unique_slug(name, user):
    """Generate a unique slug from project name."""
    base_slug = slugify(name)
    return Project.generate_unique_slug(base_slug, owner=user)


def report_creation_failure(request, summary, exc):
    """Show ``summary`` with a reference id; log ``exc`` in full under that id.

    ``summary`` is the English text, marked with ``gettext_noop`` by the
    caller: the log keeps it, the page shows it in the user's language.

    An exception's text is for operators, never for the page: a database
    error carries the failing row (schema, column order, internal ids) and
    other errors carry paths or hosts. The user sees a generic sentence and a
    short reference they can quote; the log line with the same reference has
    the traceback. Returns the reference.
    """
    from django.contrib import messages

    reference = uuid.uuid4().hex[:8]
    logger.error(
        "%s [ref %s] user=%s",
        summary,
        reference,
        getattr(request.user, "username", "?"),
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    messages.error(
        request,
        _(
            "%(summary)s Please try again; if it keeps failing, contact support "
            "with reference %(reference)s."
        )
        % {"summary": _(summary), "reference": reference},
    )
    return reference


# EOF
