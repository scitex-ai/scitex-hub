#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Git utility functions for git operations.

Provides:
- Project path retrieval
- Git identity of the signed-in user (for commits made on their behalf)
- Git command execution wrapper
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import List, Optional

from apps.infra.project_app.services import project_git

logger = logging.getLogger(__name__)


def get_project_path(project):
    """Get the filesystem path for a project."""
    from apps.infra.project_app.services.project_service_manager import (
        ProjectServiceManager,
    )

    service_manager = ProjectServiceManager(project)
    return service_manager.get_project_path()


def git_identity_env(user) -> dict:
    """Author AND committer environment for a commit made by ``user``.

    A commit made through the web UI belongs to the signed-in person. Without
    this, ``git commit`` falls back to the server's identity: on a host with
    none it fails with "Author identity unknown", and on a host with one the
    commit is misattributed to the server account.

    The environment form is used (not ``git -c user.name=...``) because
    ``GIT_AUTHOR_*`` / ``GIT_COMMITTER_*`` take precedence over every config
    level, so a stray identity in the server's environment cannot win.

    Name: full name, else username. Email: the account's email, else a
    no-reply address derived from the username that can never reach a real
    mailbox -- never a server or system identity.
    """
    from config.branding import CONTACT_DOMAIN

    name = (user.get_full_name() or "").strip() or user.username
    email = (user.email or "").strip() or (
        f"{user.username}@users.noreply.{CONTACT_DOMAIN}"
    )
    return {
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
    }


def run_git_command(
    project_path: Path,
    args: List[str],
    timeout: int = 30,
    extra_env: Optional[dict] = None,
) -> tuple[bool, str, str]:
    """
    Run a git command and return (success, stdout, stderr).

    Args:
        project_path: Path to the git repository
        args: Git command arguments (without 'git' prefix)
        timeout: Command timeout in seconds
        extra_env: Who makes a commit (``git_identity_env(request.user)``)

    Returns:
        Tuple of (success, stdout, stderr). ``stderr`` is for the log: a person is
        told :func:`services.git_words.git_failed` of it. It is always English.

    ``services.project_git`` runs it: with the settings of the Hub, with the
    credential for a transfer only, and never outside *project_path*.
    """
    try:
        result = project_git.run(
            ["git"] + args,
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=extra_env,
        )
        return result.returncode == 0, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return False, "", "Command timed out"
    except Exception as e:
        return False, "", str(e)


# EOF
