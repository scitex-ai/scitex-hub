#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Creation Type Handlers

Handle different project initialization types (gitea, github, template, git, empty).

Each handler returns True on success. On failure it records the reason with
``messages.error`` and returns False; it never deletes anything itself. The
view (create.py) owns the rollback, so every failure removes the row, the
Gitea repository AND the working tree the same way (hub#1274).
"""

import logging
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.utils.translation import gettext, gettext_noop, ngettext

from ...services.git_words import git_words
from .create_helpers import report_creation_failure

logger = logging.getLogger(__name__)

TEMPLATE_LABELS = {"minimal": "SciTeX Minimal", "research": "SciTeX Full"}


def _publish(request, project_dir, message, label):
    """Commit the scaffold in the new clone and push it to the project's repository.

    A scaffold that exists only on the Hub's disk is not a created project:
    the repository (what clones, the Gitea UI and backups see) would still be
    Gitea's bare README.

    A project with no clone -- Gitea unavailable, the degraded mode the
    post_save signal already allows -- has no repository to publish to.
    """
    from apps.infra.project_app.services.git_service import git_commit_and_push

    if not (Path(project_dir) / ".git").is_dir():
        logger.warning("No repository to publish the %s scaffold to", label)
        return True

    published, detail = git_commit_and_push(project_dir, message, branch="HEAD")
    if not published:
        logger.error("Publishing the %s scaffold failed: %s", label, detail)
        messages.error(
            request,
            gettext(
                'The "%(label)s" files were created but could not be saved to the project\'s repository.'
            )
            % {"label": label},
        )
    return published


def handle_gitea_creation(request, project):
    """Handle Gitea-based project creation."""
    try:
        # Signal already created Gitea repo, just verify it worked
        if not project.gitea_enabled or not project.gitea_repo_id:
            # If signal failed, try manual creation
            project.create_gitea_repository()

        # Refresh from DB to get latest signal updates
        project.refresh_from_db()

        # Check if clone already succeeded (done by signal)
        project_dir = (
            Path(settings.BASE_DIR)
            / "data"
            / "users"
            / project.owner.username
            / "proj"
            / project.slug
        )

        if not project_dir.exists() or not (project_dir / ".git").exists():
            # Clone to local directory if not done by signal
            success, result = project.clone_gitea_to_local()
        else:
            # Already cloned by signal
            success = True
            result = str(project_dir)

        if success:
            messages.success(
                request,
                gettext('Project "%(name)s" created successfully!')
                % {"name": project.name},
            )
            return True
        else:
            messages.error(
                request,
                gettext("Gitea repository created but clone failed: %(error)s")
                % {"error": git_words(result, project)},
            )
            logger.error(f"Clone failed for {project.slug}: {result}")
            return False

    except Exception as e:
        error_msg = str(e)
        if "already exists" in error_msg.lower() or "409" in error_msg:
            messages.error(
                request,
                gettext(
                    'Repository "%(name)s" already exists in Gitea. Please choose a different name.'
                )
                % {"name": project.name},
            )
        else:
            report_creation_failure(
                request, gettext_noop("The repository could not be created."), e
            )
        return False


def handle_github_import(request, project, manager, git_url):
    """Handle GitHub/GitLab import."""
    if not git_url:
        messages.error(request, gettext("Repository URL is required for importing"))
        return False

    try:
        # Clone from Git repository directly (no Gitea needed)
        success, error_msg = manager.clone_from_git(project, git_url)

        if success:
            messages.success(
                request,
                gettext('Project "%(name)s" imported from Git repository successfully')
                % {"name": project.name},
            )
            return True
        else:
            messages.error(
                request,
                gettext("Failed to clone repository: %(error)s") % {"error": error_msg},
            )
            return False

    except Exception as e:
        report_creation_failure(request, gettext_noop("Importing from Git failed."), e)
        return False


def handle_template_creation(
    request, project, manager, template_type, *, with_samples=True
):
    """Handle template-based project creation.

    The template step writes its scaffold into the fresh Gitea clone, so the
    result is published back to the repository; a project whose files exist
    only on the Hub's disk is not a created project.

    ``with_samples`` False leaves out the Minimal template's sample pipeline
    (``data/sample.csv``, its script, figure and references): a project made
    for an app holds only what the app and the user put there.
    """
    label = TEMPLATE_LABELS.get(template_type, template_type)
    success, path = manager.create_project_directory(
        project, use_template=True, template_type=template_type
    )
    if not success:
        messages.error(
            request,
            gettext('Could not create the project from the "%(label)s" template.')
            % {"label": label},
        )
        return False

    seeded_root = None
    if template_type == "minimal" and with_samples:
        from apps.infra.project_app.services.first_project_samples import (
            try_seed_first_project_samples,
        )

        root = manager.get_project_root_path(project) or path
        if try_seed_first_project_samples(root):
            seeded_root = root

    if getattr(project, "_template_scaffold_pending", False) and not _publish(
        request, path, f"Initialize {label} template", label
    ):
        return False

    if seeded_root is not None:
        # The sample claim gets real lineage: the starter script runs once,
        # recorded in the project's own store. It takes ~10 s and never fails
        # a creation, so the view finishes it after the redirect
        # (project_setup_background) and publishes what it made.
        project._finish_setup = _starter_run_then_publish(
            request, project, seeded_root, path
        )

    messages.success(
        request,
        gettext('Project "%(name)s" created with the %(label)s template')
        % {"name": project.name, "label": label},
    )
    return True


def _starter_run_then_publish(request, project, root, project_dir):
    """The deferred starter run, then its figure and claims pushed to the repository."""
    from apps.infra.project_app.services.first_project_samples import (
        first_project_run_step,
    )
    from apps.infra.project_app.services.git_service import git_commit_and_push

    run = first_project_run_step(request, project, root)

    def step():
        run()
        if not (Path(project_dir) / ".git").is_dir():
            return
        published, detail = git_commit_and_push(
            project_dir, "Add the example analysis results", branch="HEAD"
        )
        if not published:
            logger.error("Publishing the starter run failed: %s", detail)

    return step


def handle_git_clone(request, project, manager, git_url):
    """Handle Git repository cloning."""
    if not git_url:
        messages.error(
            request, gettext("Repository URL is required for cloning from Git")
        )
        return False

    # Create empty directory first
    success, path = manager.create_project_directory(project, use_template=False)
    if not success:
        messages.error(request, gettext("Failed to create project directory"))
        return False

    # Clone from Git repository
    success, error_msg = manager.clone_from_git(project, git_url)
    if success:
        messages.success(
            request,
            gettext('Project "%(name)s" created and cloned from Git repository')
            % {"name": project.name},
        )
    else:
        messages.error(
            request,
            gettext("Project created but cloning failed: %(error)s")
            % {"error": error_msg},
        )
    return True


def handle_empty_creation(request, project, manager):
    """Handle empty project creation."""
    success, path = manager.create_project_directory(project, use_template=False)
    if success:
        # Else a new project shows its first file as a change.
        _publish(request, path, "Describe the project", "README")
        messages.success(
            request,
            gettext('Project "%(name)s" created successfully') % {"name": project.name},
        )
        return True
    else:
        messages.error(request, gettext("Failed to create project directory"))
        return False


def handle_app_template_creation(request, project, manager):
    """Handle SciTeX App template creation with full boilerplate."""

    # Create project directory first
    success, path = manager.create_project_directory(project, use_template=False)
    if not success:
        messages.error(request, gettext("Failed to create project directory"))
        return False

    project_dir = Path(path) if isinstance(path, str) else path

    # Build manifest from form fields
    manifest = {
        "author": request.user.get_full_name() or request.user.username,
        "subtitle": request.POST.get("app_subtitle", "").strip(),
        "capabilities": [
            c.strip()
            for c in request.POST.get("app_capabilities", "").split(",")
            if c.strip()
        ],
        "allowed_extensions": [
            e.strip()
            for e in request.POST.get("app_filetypes", "").split(",")
            if e.strip()
        ],
        "wip": request.POST.get("app_wip") == "true",
        "ai_hint": request.POST.get("app_about", "").strip(),
    }

    # Scaffold complete app boilerplate via appmaker
    app_name = project.slug.replace("-", "_")
    if not (app_name.endswith("_app") or app_name.endswith("-app")):
        app_name = f"{app_name}_app"

    from scitex_hub.appmaker import init_app

    try:
        created = init_app(
            target_dir=str(project_dir),
            name=app_name,
            icon=request.POST.get("app_icon", "fas fa-puzzle-piece").strip(),
            description=request.POST.get("app_about", "").strip(),
            manifest=manifest,
            license_id=request.POST.get("app_license", "AGPL-3.0").strip(),
        )
        logger.info("Scaffolded %d files for app %s", len(created), app_name)
    except Exception as e:
        report_creation_failure(
            request, gettext_noop("Could not create the app scaffold."), e
        )
        return False

    if not _publish(request, project_dir, "Initialize SciTeX app scaffold", "app"):
        return False

    # Mark as app project from creation (not just at submission)
    project.is_app = True
    project.app_status = "draft"
    project.save(update_fields=["is_app", "app_status"])

    # Create scaffold repo in scitex-apps org (reverse-fork model)
    from apps.workspace.apps_app.views.api_registry import _create_app_repo

    description = request.POST.get("app_about", "").strip()
    _create_app_repo(project.slug, description=description)
    logger.info("Created scitex-apps/%s scaffold repo", project.slug)

    messages.success(
        request,
        ngettext(
            'App project "%(name)s" created with %(count)d boilerplate file',
            'App project "%(name)s" created with %(count)d boilerplate files',
            len(created),
        )
        % {"name": project.name, "count": len(created)},
    )
    return True


def handle_scitex_initialization(request, project, manager):
    """Initialize SciTeX Writer template if requested."""
    success, writer_path = manager.initialize_scitex_writer_template(project)
    if success:
        messages.success(request, gettext("SciTeX Writer workspace is ready"))
    else:
        messages.warning(
            request,
            gettext("Project created but SciTeX Writer template initialization failed"),
        )


# EOF
