#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-10-20 20:15:00 (ywatanabe)"
# File: ./apps/workspace_app/git_operations.py

"""
Git operations for SciTeX Hub

Provides helper functions for git operations on Django projects
that are backed by Gitea repositories.
"""

import logging
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

from django.utils.translation import gettext as _

# SECURITY: the origin-credential scrub lives in ONE module (gitea_app owns
# Gitea credential concerns). Re-exported here so existing import paths --
# notably project_initialization.py -- keep working unchanged.
from apps.infra.gitea_app.services.origin_scrub import (  # noqa: F401
    OriginScrubResult,
    OriginScrubStatus,
    sanitize_origin_url,
    strip_url_credentials,
)
from apps.infra.project_app.services import project_git
from apps.infra.project_app.services.project_git import bring

logger = logging.getLogger(__name__)


def git_commit_and_push(
    project_dir: Path,
    message: str,
    files: Optional[List[str]] = None,
    branch: str = "develop",
    push: bool = True,
) -> Tuple[bool, str]:
    """
    Commit changes and optionally push to Gitea.

    Args:
        project_dir: Path to project directory (must be a git repo)
        message: Commit message
        files: List of files to commit (None = all changes)
        branch: Branch name (default: develop)
        push: Whether to push to remote (default: True)

    Returns:
        Tuple of (success: bool, output: str). When it failed, the output is a
        sentence for the person; what git wrote is in the log.
    """
    from .git_words import git_failed
    from .keys_in_changes import KeysInChange, check_commit, checked_options

    try:
        project_dir = Path(project_dir)

        if not (project_dir / ".git").exists():
            return False, git_failed("not a git repository", what="commit")

        # Add files
        if files:
            for file in files:
                result = project_git.run(
                    ["git", "add", file],
                    cwd=project_dir,
                    capture_output=True,
                    text=True,
                )
                if result.returncode != 0:
                    return False, git_failed(result.stderr, what="add")
        else:
            # Add all changes
            result = project_git.run(
                ["git", "add", "."],
                cwd=project_dir,
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode != 0:
                return False, git_failed(result.stderr, what="add")

        # Check if there are changes to commit
        status = project_git.run(
            ["git", "status", "--porcelain"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=60,
        )

        if not status.stdout.strip():
            return True, "No changes to commit"

        checked = check_commit(project_dir)

        # Commit
        result = project_git.run(
            ["git", "commit", "-m", message],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=60,
        )

        if result.returncode != 0:
            words = f"{result.stderr}\n{result.stdout}"
            return False, git_failed(words, what="commit")

        commit_output = result.stdout

        # ``project_git`` gives the credential to this call only.
        if push:
            result = project_git.run(
                ["git", "push", *checked_options(project_dir, checked)]
                + ["origin", branch],
                cwd=project_dir,
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                # If push fails, commit is still local
                words = git_failed(result.stderr, what="push")
                saved = _("Your commit is saved in the project.")
                return False, f"{words} {saved}"

            return True, f"✓ Committed and pushed to {branch}\n{commit_output}"

        return True, f"✓ Committed locally\n{commit_output}"

    except KeysInChange as stopped:
        return False, stopped.words()
    except subprocess.TimeoutExpired as exc:
        words = f"Command timed out after {exc.timeout:g} s"
        return False, git_failed(words, what=str(exc.cmd[1]))
    except Exception as e:
        logger.exception(f"Git operation failed for {project_dir}")
        return False, git_failed(str(e), what="commit")


def git_pull(project_dir: Path, branch: str = "develop") -> Tuple[bool, str]:
    """
    Pull latest changes from Gitea.

    Args:
        project_dir: Path to project directory
        branch: Branch to pull from

    Returns:
        Tuple of (success: bool, output: str)
    """
    try:
        project_dir = Path(project_dir)

        if not (project_dir / ".git").exists():
            return False, f"Not a git repository: {project_dir}"

        # Fetch first.
        result = project_git.run(
            ["git", "fetch", "origin"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return False, f"git fetch failed: {result.stderr}"

        # Pull
        result = project_git.run(
            ["git", "pull", "origin", branch],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return False, f"git pull failed: {result.stderr}"

        return True, result.stdout

    except subprocess.TimeoutExpired:
        return False, "git pull timeout"
    except Exception as e:
        logger.exception(f"Git pull failed for {project_dir}")
        return False, str(e)


def auto_commit_file(
    project_dir: Path, filepath: str, message: str = None
) -> Tuple[bool, str]:
    """
    Automatically commit and push a single file.

    Useful for Writer and Scholar modules when files are edited.

    Args:
        project_dir: Path to project directory
        filepath: Relative path to file (e.g., 'paper/manuscript.tex')
        message: Commit message (auto-generated if None)

    Returns:
        Tuple of (success: bool, output: str)

    Example:
        >>> # In Writer module after saving manuscript
        >>> auto_commit_file(
        ...     project.git_clone_path,
        ...     'paper/01_manuscript/main.tex',
        ...     'Update manuscript introduction'
        ... )
    """
    if message is None:
        message = f"Auto-save: {filepath}"

    return git_commit_and_push(
        project_dir=project_dir,
        message=message,
        files=[filepath],
        branch="develop",
        push=True,
    )


def init_git_repo_with_gitea_remote(
    local_dir: Path, gitea_clone_url: str, username: str, email: str
) -> bool:
    """
    Initialize a git repository and set up Gitea as remote.

    Args:
        local_dir: Path to local directory
        gitea_clone_url: Gitea clone URL
        username: Git user name
        email: Git user email

    Returns:
        True if successful
    """
    try:
        local_dir = Path(local_dir)
        local_dir.mkdir(parents=True, exist_ok=True)

        # Initialize git repo
        bring.create(local_dir)

        # Configure user
        project_git.run(
            ["git", "config", "user.name", username],
            cwd=local_dir,
            capture_output=True,
            check=True,
        )

        project_git.run(
            ["git", "config", "user.email", email],
            cwd=local_dir,
            capture_output=True,
            check=True,
        )

        # Add remote
        project_git.run(
            ["git", "remote", "add", "origin", gitea_clone_url],
            cwd=local_dir,
            capture_output=True,
            check=True,
        )

        # Create initial commit
        project_git.run(
            ["git", "commit", "--allow-empty", "-m", "Initial commit"],
            cwd=local_dir,
            capture_output=True,
            check=True,
        )

        logger.info(f"✓ Initialized git repo with Gitea remote: {local_dir}")
        return True

    except subprocess.CalledProcessError as e:
        logger.error(f"Git initialization failed: {e.stderr}")
        return False
    except Exception as e:
        logger.error(f"Failed to initialize git repo: {e}")
        return False


# EOF
