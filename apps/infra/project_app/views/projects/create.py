#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Create Views

Handle project creation with various initialization options.

A local creation is all-or-nothing: if any step fails, the row, its Gitea
repository and its working tree are removed, and the form comes back holding
the user's input and the reason (hub#1273, hub#1274).
"""

from __future__ import annotations

import logging
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext, gettext_noop

from ...models import Project, RemoteCredential
from ...services.project_creation import (
    discard_failed_creation,
    find_leftover,
    gitea_is_configured,
    has_repository,
    move_leftover_aside,
    user_project_path,
)
from ...services.project_readiness import is_preparing
from ...services.project_setup_background import finish_setup
from ...services.project_utils import set_current_project
from ...services.paper_import import writer_takes_a_zip
from ...services.return_to_app import (
    NEXT_PARAM,
    is_app_path,
    next_app_context,
    safe_next,
    with_project,
)
from ...services.writer_template_mirror import prepare_writer_template
from .bring_paper import brings_paper
from .create_handlers import (
    handle_app_template_creation,
    handle_empty_creation,
    handle_git_clone,
    handle_gitea_creation,
    handle_github_import,
    handle_scitex_initialization,
    handle_template_creation,
)
from .create_helpers import (
    LOCAL_CREATION_TABS,
    SCAFFOLD_TEMPLATES,
    generate_unique_slug,
    get_template_map,
    report_creation_failure,
    validate_project_name,
    verify_gitea_availability,
)
from .create_remote import create_remote_project

logger = logging.getLogger(__name__)

OFFERED_TEMPLATES = frozenset(
    template for init, template in LOCAL_CREATION_TABS.values() if init == "template"
)


def _tab_for(init_type, template_type):
    """The /new/ tab a POST came from, so a re-rendered form reopens it."""
    for tab, fields in LOCAL_CREATION_TABS.items():
        if fields == (init_type, template_type if init_type == "template" else ""):
            return tab
    return {"github": "import", "git": "import"}.get(init_type, "minimal")


def _project_being_made(user, name):
    """The user's project of this name whose creation is still running."""
    if not name:
        return None
    project = Project.objects.filter(owner=user, name=name, preparing=True).first()
    return project if is_preparing(project) else None


def _typed(request):
    """What the form holds, to show it again."""
    fields = request.POST
    init_type = fields.get("init_type", "empty")
    kind = fields.get("project_type", "local")
    return {
        "active_tab": "remote"
        if kind in ("remote", "trip")
        else _tab_for(init_type, fields.get("template_type", "research")),
        "name": fields.get("name", ""),
        "description": fields.get("description", "").strip(),
        "init_type": init_type,
        "visibility": "public" if fields.get("visibility") == "public" else "private",
        "git_url": fields.get("git_url", "").strip(),
        "next_url": safe_next(request, fields.get(NEXT_PARAM, "")),
    }


def _render_form(request, values, status=200):
    """The /new/ page again, holding what the user typed."""
    context = {
        "template_map": get_template_map(),
        "brings_paper": brings_paper(values.get("next_url", "")),
        "writer_takes_a_zip": writer_takes_a_zip(),
        "remote_credentials": RemoteCredential.objects.filter(
            user=request.user, is_active=True
        ).order_by("name"),
        **next_app_context(values.get("next_url", "")),
        **values,
    }
    return render(request, "project_app/projects/create.html", context, status=status)


def _still_leading_to(next_url, response):
    """A creation sent back to the empty form keeps the app it was started for."""
    if next_url and response.get("Location") == reverse("project_create"):
        response["Location"] += "?" + urlencode({NEXT_PARAM: next_url})
    return response


def _create_local_project(request, manager, fields):
    """Save the row and run the chosen initialisation; True when it all worked.

    Records the reason with ``messages`` on failure. An unexpected exception
    is a failure like any other: it must reach the rollback, not a 500 that
    leaves a half-made project behind.
    """
    init_type = fields["init_type"]
    template_type = fields["template_type"]
    project = Project(
        name=fields["name"],
        slug=fields["slug"],
        description=fields["description"],
        owner=request.user,
        # Set at create time: the post_save Gitea signal reads it.
        visibility=fields["visibility"],
        # Visible to other requests from this save on; apps opened before
        # the last step below show "Preparing your project" (project_readiness).
        preparing=True,
    )
    # Gitea creates and clones the repository; for a scaffold template its
    # generic Writer seed must leave that clone to the template step.
    project._template_scaffold_pending = (
        init_type == "template" and template_type in SCAFFOLD_TEMPLATES
    )
    try:
        project.save()
        # The post_save signal logs a failed repository request and moves on.
        # Where a Gitea is configured, a project without its repository is a
        # half-made project (seen on dev: a 10 s Gitea read timeout left a
        # Recommended project with no repository), so it is a failure here.
        # The Blank tab retries the request itself in handle_gitea_creation.
        if (
            init_type in ("template", "empty")
            and gitea_is_configured()
            and not has_repository(project)
        ):
            messages.error(
                request,
                gettext(
                    "The project's repository could not be created on the Git server."
                ),
            )
            return project, False
        if init_type == "gitea":
            ok = handle_gitea_creation(request, project)
        elif init_type == "github":
            ok = handle_github_import(request, project, manager, fields["git_url"])
        elif init_type == "template" and template_type == "app":
            ok = handle_app_template_creation(request, project, manager)
        elif init_type == "template":
            ok = handle_template_creation(
                request,
                project,
                manager,
                template_type,
                with_samples=fields["with_samples"],
            )
        elif init_type == "git":
            ok = handle_git_clone(request, project, manager, fields["git_url"])
        else:
            ok = handle_empty_creation(request, project, manager)
    except Exception as exc:
        report_creation_failure(request, gettext_noop("Project creation failed."), exc)
        ok = False
    return project, ok


@login_required
def project_create(request):
    """Create new project — unified tabbed page."""
    if request.method == "POST":
        # The max_projects quota (config/settings/quotas.py + UserQuota) and
        # spend controls: a new project is a storage write, refused when the
        # account's storage is read-only (cap reached or restricted).
        from apps.infra.spend_app.decorators import refusal_response, wants_json
        from apps.infra.spend_app.services import gate

        try:
            gate.require_new_project(request.user)
        except gate.Refused as exc:
            if wants_json(request):
                return refusal_response(request, exc)
            messages.error(request, exc.message)
            typed = {**_typed(request), "account_is_full": exc.code == "quota_exceeded"}
            return _render_form(request, typed, status=exc.http_status)

        name = request.POST.get("name", "")
        description = request.POST.get("description", "").strip()
        init_type = request.POST.get("init_type", "empty")
        template_type = request.POST.get("template_type", "research")
        git_url = request.POST.get("git_url", "").strip()
        init_scitex = request.POST.get("init_scitex") == "true"
        visibility = (
            "public" if request.POST.get("visibility") == "public" else "private"
        )
        # The app the user started from, to return to with the project open.
        next_url = safe_next(request, request.POST.get(NEXT_PARAM, ""))

        # Project type (local or remote)
        project_type = request.POST.get("project_type", "local")

        # Remote project fields
        remote_credential_id = request.POST.get("remote_credential_id")
        remote_path = request.POST.get("remote_path", "").strip()

        # Handle remote project creation separately
        if project_type == "remote":
            return _still_leading_to(
                next_url,
                create_remote_project(
                    request, name, description, remote_credential_id, remote_path
                ),
            )

        # Handle TRIP project creation separately
        if project_type == "trip":
            from .create_trip import create_trip_project

            return _still_leading_to(
                next_url,
                create_trip_project(
                    request, name, description, remote_credential_id, remote_path
                ),
            )

        # Initialize directory manager for all init types (local projects only)
        from apps.infra.project_app.services.project_filesystem import (
            get_project_filesystem_manager,
        )

        manager = get_project_filesystem_manager(request.user)

        # If importing from Git and no name provided, extract from URL
        if not name and git_url and init_type in ["github", "git"]:
            name = Project.extract_repo_name_from_url(git_url)

        form_values = {**_typed(request), "name": name}

        # The same form sent again (double click, a resent POST) while its
        # project is still being made lands on that project, not on an
        # "already exists" error that hides the creation in progress.
        in_progress = _project_being_made(request.user, name)
        if in_progress is not None:
            if next_url:
                return redirect(with_project(next_url, in_progress))
            return redirect(
                "project_app:get_started",
                username=request.user.username,
                slug=in_progress.slug,
            )

        # Validate project name
        is_valid, error_msg = validate_project_name(request, name)
        if not is_valid:
            messages.error(request, error_msg)
            return _render_form(request, form_values)

        if init_type == "template" and template_type not in OFFERED_TEMPLATES:
            messages.error(
                request,
                gettext('Unknown project template "%(name)s".')
                % {"name": template_type},
            )
            return _render_form(request, form_values)

        # Generate slug and verify Gitea availability
        unique_slug = generate_unique_slug(name, request.user)
        is_available, gitea_msg = verify_gitea_availability(
            request, request.user, unique_slug
        )
        if not is_available:
            messages.error(request, gitea_msg)
            return _render_form(request, form_values)
        elif gitea_msg:  # Warning case
            messages.warning(request, gitea_msg)

        # A folder no project owns would pass for this project's clone.
        leftover = find_leftover(request.user, unique_slug)
        if leftover is not None:
            try:
                move_leftover_aside(request.user, leftover)
            except OSError:
                logger.exception("Could not move leftover folder %s", leftover)
                messages.error(
                    request,
                    gettext(
                        'Files from an earlier attempt named "%(name)s" are in the way and could not be cleared. Please choose another name or contact support.'
                    )
                    % {"name": name},
                )
                return _render_form(request, form_values)

        project, ok = _create_local_project(
            request,
            manager,
            {
                "name": name,
                "slug": unique_slug,
                "description": description,
                "visibility": visibility,
                "init_type": init_type,
                "template_type": template_type,
                "git_url": git_url,
                # A project made for an app, or for a paper of the user's
                # own, gets no generic sample files: data/ holds the user's
                # primary sources only.
                "with_samples": not (is_app_path(next_url) or brings_paper(next_url)),
            },
        )
        if not ok:
            discard_failed_creation(
                project, user_project_path(request.user, unique_slug)
            )
            messages.error(
                request,
                gettext(
                    "Nothing was kept, so you can try again with the same name. "
                    "Your entries are below."
                ),
            )
            return _render_form(request, form_values)

        # Initialize SciTeX Writer template if requested
        if init_scitex:
            handle_scitex_initialization(request, project, manager)

        # The project may be opened in any app once its last step has run.
        # A slow last step a handler left (the Minimal starter run) finishes
        # after the redirect; until then the project shows "Preparing".
        finish_setup(
            project,
            getattr(project, "_finish_setup", None),
            project_dir=user_project_path(request.user, unique_slug),
        )

        # Creating a project is choosing it: it becomes the active project
        # (the same stores the home "Active project" picker writes), and the
        # user lands on its next steps instead of a bare README (UX audit M2).
        set_current_project(request, project)
        if next_url:
            # Started from an app: back to it, with the new project open.
            return redirect(with_project(next_url, project))
        return redirect(
            "project_app:get_started", username=request.user.username, slug=project.slug
        )

    next_url = safe_next(request, request.GET.get(NEXT_PARAM, ""))
    # GET request - unified tabbed page (type= param selects initial tab via JS)
    # The user is about to create a project: have the local Writer template
    # ready (a background fetch at most; the page never waits for it).
    prepare_writer_template()
    template_map = get_template_map()
    remote_credentials = RemoteCredential.objects.filter(
        user=request.user, is_active=True
    ).order_by("name")

    next_url = safe_next(request, request.GET.get(NEXT_PARAM, ""))
    context = {
        "template_map": template_map,
        "remote_credentials": remote_credentials,
        "next_url": next_url,
        **next_app_context(next_url),
        "writer_takes_a_zip": writer_takes_a_zip(),
        "brings_paper": brings_paper(next_url),
    }

    return render(request, "project_app/projects/create.html", context)


# EOF
