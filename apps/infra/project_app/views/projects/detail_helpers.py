#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Detail Helper Functions

Utilities for fetching repository file information and README content.
"""

import logging

from apps.infra.project_app.services import project_git

from ...services.file_findings import may_give
from ...services.filesystem.permissions import is_vcs_metadata
from ...services.last_changes import last_changes
from ...services.project_history import has_history

logger = logging.getLogger(__name__)


def get_directory_contents(project_path, skip_git=False, folder="", hidden=True):
    """
    Get files and directories of one folder of a project with git info.

    Args:
        project_path: Root path of the project
        skip_git: If True, skip git info lookups (for remote/trip projects)
        folder: Path of the folder below the root ("" is the root); its
            entries' paths are relative to the project
        hidden: Whether names that start with a dot are listed (members only)

    Returns:
        tuple: (files_list, dirs_list)
    """
    files = []
    dirs = []
    empty_git = {"author": "", "time_ago": "", "message": "", "hash": ""}

    if not project_path or not project_path.exists():
        return files, dirs

    try:
        listed = project_path / folder
        items = [
            item
            for item in listed.iterdir()
            if not is_vcs_metadata(item) and (hidden or not item.name.startswith("."))
        ]

        # Batch-fetch git info for all items in a single subprocess call
        if skip_git:
            batch_git = {}
        else:
            all_names = [item.name for item in items]
            batch_git = last_changes(project_path, all_names, folder)

        for item in items:
            git_info = batch_git.get(item.name, empty_git)

            if item.is_file():
                files.append(
                    {
                        "name": item.name,
                        "path": str(item.relative_to(project_path)),
                        "size": item.stat().st_size,
                        "modified": item.stat().st_mtime,
                        "author": git_info.get("author", ""),
                        "time_ago": git_info.get("time_ago", ""),
                        "message": git_info.get("message", ""),
                        "hash": git_info.get("hash", ""),
                    }
                )
            elif item.is_dir():
                dirs.append(
                    {
                        "name": item.name,
                        "path": str(item.relative_to(project_path)),
                        "author": git_info.get("author", ""),
                        "time_ago": git_info.get("time_ago", ""),
                        "message": git_info.get("message", ""),
                        "hash": git_info.get("hash", ""),
                    }
                )
    except Exception:
        pass

    # Sort: directories first, then files
    dirs.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: x["name"].lower())

    return files, dirs


def get_readme_content(project_path, project, user):
    """
    Get README.md content converted to HTML if exists.

    Args:
        project_path: The directory to look in
        project: The project it belongs to
        user: Who reads it (a file with a virus finding is for members only)

    Returns:
        tuple: (readme_content, readme_html)
    """
    readme_content = None
    readme_html = None

    if not project_path or not project_path.exists():
        return readme_content, readme_html

    try:
        readme_path = project_path / "README.md"
        if readme_path.exists() and may_give(user, project, readme_path):
            readme_content = readme_path.read_text(encoding="utf-8")
            from apps.user_content import render_user_markdown

            readme_html = render_user_markdown(
                readme_content, extensions=["fenced_code", "tables"]
            )
    except Exception:
        pass

    return readme_content, readme_html


def get_branches(project_path, current_branch):
    """
    Get list of git branches from project.

    Args:
        project_path: Root path of the project
        current_branch: Default current branch

    Returns:
        tuple: (branches_list, current_branch)
    """
    branches = []

    if not has_history(project_path):
        return [current_branch] if current_branch else ["develop"], current_branch

    try:
        result = project_git.run(
            ["git", "branch", "-a"],
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            for line in result.stdout.split("\n"):
                line = line.strip()
                if line:
                    # Remove * prefix and remotes/origin/ prefix
                    branch = line.replace("*", "").strip()
                    branch = branch.replace("remotes/origin/", "")
                    if branch and branch not in branches:
                        branches.append(branch)
                    # Check if this is the current branch
                    if line.startswith("*"):
                        current_branch = branch
    except Exception as e:
        logger.debug(f"Error getting branches: {e}")

    if not branches:
        branches = [current_branch] if current_branch else ["develop"]

    return branches, current_branch


# EOF
