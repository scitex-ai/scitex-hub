"""Names that start with a dot are for the members of a project.

A public project publishes its files, not the folders in which tools and apps
keep their own (``.scitex``, ``.github`` ...): ``is_hidden_repository_path``.
Whoever lists, packs or compares files for somebody asks here what to leave out,
so that a visitor meets no name that leads nowhere, and no text either.
"""

from __future__ import annotations

import os

from .file_findings import kept_from, without
from .filesystem.permissions import (
    VCS_METADATA_COMPONENTS,
    is_hidden_repository_path,
    is_project_member,
)

#: Git path arguments (after ``--``): no hidden file, no file in a hidden folder.
_GIT_WITHOUT = (":(exclude,glob)**/.*", ":(exclude,glob)**/.*/**")


def hides_from(user, project) -> bool:
    """Whether *user* gets the files of *project* without the hidden ones."""
    return not is_project_member(user, project)


def closed_to(user, project, path) -> bool:
    """Whether *path* is a hidden one that *user* must not be given."""
    return is_hidden_repository_path(path or "") and hides_from(user, project)


def hidden_left_out(user, project) -> list[str]:
    """Git path arguments (after ``--``) that leave out what is hidden from *user*."""
    return list(_GIT_WITHOUT) if hides_from(user, project) else []


def git_paths_left_out(user, project) -> list[str]:
    """The same, and without the files a virus scan found something in."""
    return [*without(kept_from(user, project)), *hidden_left_out(user, project)]


def published(tree: list[dict]) -> list[dict]:
    """A file tree without hidden names, at any depth."""
    return [
        {**item, "children": published(item["children"])}
        if item.get("children")
        else item
        for item in tree
        if not item["name"].startswith(".")
    ]


def keeps_files(project) -> bool:
    """Whether a visitor is told that there are files for the members only."""
    if project is None or getattr(project, "project_type", "local") == "remote":
        return False
    try:
        names = os.listdir(project.get_local_path())
    except (OSError, TypeError):
        return False
    return any(
        name.startswith(".") and name.casefold() not in VCS_METADATA_COMPONENTS
        for name in names
    )
