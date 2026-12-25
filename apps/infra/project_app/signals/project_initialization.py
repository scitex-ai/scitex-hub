#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-29 04:54:30 (ywatanabe)"

"""
Signals for project initialization.

Handles cloning of Gitea repositories and bibliography structure setup.
"""

import logging
import subprocess
from pathlib import Path

from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.infra.accounts_app.services.public_address import public_address
from apps.infra.project_app.services import project_git

from ..models import Project
from .project_init_helpers import _initialize_scitex_structure

logger = logging.getLogger(__name__)


def _is_clone_of(project, project_dir: Path) -> bool:
    """Whether the repository in *project_dir* is the project's own."""
    origin = project_git.run(
        ["git", "remote", "get-url", "origin"],
        cwd=project_dir,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()
    own = project_git.address_of(project).removeprefix(project_git.server())
    return origin.removesuffix(".git").lower().endswith(own.removesuffix(".git").lower())


def _clone_gitea_repo_to_data_dir(project, *, scaffold: bool = True) -> bool:
    """
    Clone Gitea repository to Django's data directory.

    Creates a working tree at: /data/users/{username}/proj/{project_slug}/
    """
    try:
        # Get project data directory - org-owned or user-owned
        if project.is_org_owned:
            base_dir = (
                Path(settings.BASE_DIR)
                / "data"
                / "organizations"
                / project.org_owner.slug
                / "proj"
            )
        else:
            base_dir = (
                Path(settings.BASE_DIR)
                / "data"
                / "users"
                / project.owner.username
                / "proj"
            )
        if not project.is_org_owned:
            from apps.infra.accounts_app.services.home_guard import (
                home_refusal_reason,
            )

            reason = home_refusal_reason(project.owner.username)
            if reason:
                logger.warning(
                    "Not cloning %s into %s: %s", project.slug, base_dir, reason
                )
                return False
        base_dir.mkdir(parents=True, exist_ok=True)

        project_dir = base_dir / project.slug

        from apps.infra.project_app.services.project_git.bring import (
            cannot_be_opened,
            clone_own,
        )

        # Skip if directory already exists and is a git repo that works
        if (project_dir / ".git").exists() and not cannot_be_opened(project_dir):
            logger.info(f"Project directory already exists as git repo: {project_dir}")
            return _is_clone_of(project, project_dir)

        # A folder without a repository is not rubbish: many projects are only
        # files. They stay, and the history is added to them.
        had_files = project_dir.is_dir() and any(project_dir.iterdir())

        # Clone from Gitea using HTTP. The token is supplied per-op (not
        # embedded in origin); see the clone call below.
        #
        # Build the clone URL from the in-container Gitea service hostname
        # (``settings.GITEA_URL``, defaults to ``http://gitea:3000`` in
        # docker-compose deployments) rather than trusting
        # ``project.gitea_clone_url``. Gitea's API reports ``clone_url`` from
        # its own ``ROOT_URL`` config, which is set to the host-visible URL
        # (e.g. ``http://localhost:3000`` in prod, ``https://git.scitex.ai``
        # publicly). Neither of those resolves the same way from inside the
        # django container, so trusting the API value cloned to an
        # unreachable host and the broad ``except`` below swallowed the
        # subprocess failure — surfaced during operator-12834 publish demo.
        # ``settings.GITEA_URL`` is the URL Django ALREADY uses to talk to
        # Gitea (see GiteaClient), so it's the right source of truth.
        clone_url = project_git.address_of(project)

        # The credential goes to this one ``git`` process in its environment,
        # never into the address: ``.git/config`` is mounted into the user's
        # console, and a token there could be read by others (see
        # ``services.project_git``).
        logger.info(f"Cloning Gitea repo to: {project_dir}")
        logger.info(f"  From: {clone_url}")  # credential-less URL

        cloned, why = clone_own(project, project_dir, timeout=60)

        if cloned:
            logger.info(f"✓ Gitea repo cloned to: {project_dir}")

            # Set git config for this repo
            project_git.run(
                [
                    "git",
                    "config",
                    "user.name",
                    project.owner.get_full_name() or project.owner.username,
                ],
                cwd=project_dir,
                capture_output=True,
            )
            project_git.run(
                ["git", "config", "user.email", public_address(project.owner)],
                cwd=project_dir,
                capture_output=True,
            )

            # Belt-and-braces: assert origin carries NO embedded credential.
            # Push/pull authenticate per-op via services.project_git, so the
            # token must never appear in this repo's .git/config (which is
            # bind-mounted into the user's sandbox).
            #
            # THE RESULT IS CHECKED. It used to be discarded, which means a
            # scrub that could not run would have said nothing at all. A
            # security control whose failure is thrown away is not a control.
            #
            # NOTE (2026-07-30): an earlier version of this comment blamed a
            # prod-wide git rc=128 ("dubious ownership"). That was a
            # MEASUREMENT ERROR -- docker exec defaults to root, while this
            # process runs as uid 1000 and the repo files are owned by uid
            # 1000, so git works fine here. The 6-of-46 poisoned .git/config
            # files were real, but the likely cause is that this scrub only
            # runs at project CREATE time, so repos predating the fix were
            # never covered. Checking the result is still right; the reason
            # given for it was wrong. See hub-git-safedir-durable.
            from apps.infra.project_app.services.git_service import (
                sanitize_origin_url,
            )

            scrub = sanitize_origin_url(project_dir)
            if not scrub.is_safe:
                # Loud, and actionable: name the repo, the outcome and the why.
                # Deliberately NOT raising -- project creation must not fail
                # because a scrub could not run -- but this must never again be
                # a silent no-op.
                logger.error(
                    "SECURITY: origin credential scrub did not confirm %s is "
                    "clean (status=%s): %s. This repo is bind-mounted into the "
                    "user's sandbox; a credential in .git/config would be "
                    "readable cross-tenant. Investigate before trusting it.",
                    project_dir,
                    scrub.status.value,
                    scrub.detail or "no detail",
                )

            # Update project model with clone path
            project.git_clone_path = str(project_dir)
            project.directory_created = True
            if getattr(project, "pk", 0) is not None:  # a restore saves it later
                project.save(update_fields=["git_clone_path", "directory_created"])

            # Which shared image this project was made with. A template
            # creation records it after its scaffold lands: the scaffold
            # refuses a clone that already holds files.
            if not getattr(project, "_template_scaffold_pending", False):
                from apps.infra.project_app.services.agent_environment import (
                    try_record_environment,
                )

                try_record_environment(project_dir)

            # Setup Python virtual environment with scitex (DISABLED - use shared scitex)
            # _setup_project_venv(project, project_dir)

            # Initialize scitex structure (writer + scholar + integration)
            # Skip for app projects — they don't need writer/scholar — and for
            # a template creation, whose template step owns this clone. Skip for a
            # folder that had files: this step commits and pushes all it finds.
            if (
                scaffold
                and not project.is_app
                and not had_files
                and not getattr(project, "_template_scaffold_pending", False)
            ):
                _initialize_scitex_structure(project, project_dir)
            return True

        else:
            logger.error(f"Failed to clone repo: {why}")

    except subprocess.TimeoutExpired:
        logger.error(f"Git clone timeout for {project.slug}")
    except Exception as e:
        logger.error(f"Failed to clone Gitea repo for {project.slug}: {e}")
        logger.exception("Full traceback:")
    return False


@receiver(post_save, sender=Project)
def on_project_created_init_bibliography(sender, instance, created, **kwargs):
    """
    Ensure bibliography directory structure exists after project creation.

    This creates the basic directory structure and symlinks for bibliography
    management, but does NOT parse or merge files (that's opt-in).
    """
    # Only run for newly created projects with git clone path
    if (
        not created
        or not instance.git_clone_path
        or getattr(instance, "_template_scaffold_pending", False)
    ):
        return

    try:
        from apps.infra.project_app.services.bibliography_manager import (
            ensure_bibliography_structure,
        )

        project_path = Path(instance.git_clone_path)
        if project_path.exists():
            results = ensure_bibliography_structure(project_path)
            if results["success"]:
                logger.info(f"✓ Bibliography structure initialized for {instance.slug}")
            else:
                logger.warning(
                    f"Bibliography structure initialization had errors: {results['errors']}"
                )

    except Exception as e:
        # Non-critical error, log and continue
        logger.warning(
            f"Failed to initialize bibliography structure for {instance.slug}: {e}"
        )


# EOF
