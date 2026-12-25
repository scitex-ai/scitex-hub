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
        extra_env: Variables layered over the auth env (e.g.
            ``git_identity_env(request.user)`` for a commit)

    Returns:
        Tuple of (success, stdout, stderr). ``stderr`` is for the log: a person is
        told :func:`services.git_words.git_failed` of it. It is always English.

    Network operations reached through this wrapper (``push`` / ``pull`` /
    ``fetch``) must authenticate to Gitea, and the credential is supplied
    per-invocation through the ENVIRONMENT rather than through the origin URL
    -- ``.git/config`` is bind-mounted read/write into the user's console, so
    a token written there leaks the platform admin credential across tenants
    (sec-gitea-admin-token-plaintext-in-user-gitconfig).

    ``build_gitea_auth_env()`` is applied to EVERY invocation, not only the
    network ones: the header it installs is scoped to the Gitea origin
    (``http.<gitea-url>.extraHeader``), so it is inert for a local-only
    command, and deciding per-verb is the kind of branch that goes stale the
    next time a verb is added. It also sets ``GIT_TERMINAL_PROMPT=0``, so a
    missing credential fails loud instead of hanging on a prompt no server
    process can answer.
    """
    from apps.infra.project_app.services.git_service import build_gitea_auth_env
    from apps.infra.project_app.services.git_words import GIT_IN_ENGLISH

    env = build_gitea_auth_env()
    env.update(GIT_IN_ENGLISH)
    # The project's own repository or none: Git would go on in the folders above,
    # and answer for a repository that knows nothing of the project's files.
    env["GIT_CEILING_DIRECTORIES"] = str(Path(project_path).resolve().parent)
    if extra_env:
        env.update(extra_env)

    try:
        result = subprocess.run(
            ["git"] + args,
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        return result.returncode == 0, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return False, "", "Command timed out"
    except Exception as e:
        return False, "", str(e)


# EOF
