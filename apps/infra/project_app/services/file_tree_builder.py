"""
File Tree Builder Service

Builds project file tree data structure.
Used by both the API view and template pre-seeding for instant tree rendering.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..services import grades
from ..services.git_status import get_git_status
from .filesystem.permissions import (
    VCS_METADATA_COMPONENTS,
    is_vcs_metadata,
    resolve_repository_path,
)
from .hidden_files import hides_from, published

logger = logging.getLogger(__name__)

#: Dot-entries a file listing still shows; every other name starting with "."
#: is hidden (per-user tool configuration such as ``.mcp.json``).
LISTED_DOT_NAMES = frozenset(
    {
        ".gitignore",
        ".gitkeep",
        # Writer + Scholar workspaces of a SciTeX project live here.
        ".scitex",
    }
)
#: Tool and environment directories a file listing never shows.
SKIPPED_NAMES = frozenset({"__pycache__", "node_modules", ".venv", "venv"})


def is_listed_name(name: str) -> bool:
    """Whether a directory entry named ``name`` appears in a file listing.

    The one listing rule, shared by the workspace file tree and the
    ``hub/files`` API. VCS metadata is never listed; whether a folder ``CVS``
    is that, only its files tell (``resolve_repository_path``).
    """
    if name.casefold() in VCS_METADATA_COMPONENTS:
        return False
    if name.startswith(".") and name not in LISTED_DOT_NAMES:
        return False
    return name not in SKIPPED_NAMES


def build_project_file_tree(project, reader=None) -> Optional[dict]:
    """The file tree as *reader* may see it (:func:`_whole_tree`).

    Without a reader it is the whole one. Somebody who is no member of the project
    gets no hidden names (:mod:`.hidden_files`).
    """
    found = _whole_tree(project, reader)
    if found is None or reader is None or not hides_from(reader, project):
        return found
    return {**found, "treeData": published(found["treeData"])}


def _whole_tree(project, reader) -> Optional[dict]:
    """Build file tree JSON for a project.

    Returns dict with {"success": True, "treeData": [...], "gitSummary": {...}}
    matching the format expected by TreeDataLoader's sessionStorage cache,
    or None if the project directory doesn't exist.
    """
    # Remote projects: check connection_mode to dispatch TRIP vs SSHFS
    if project.project_type == "remote":
        if (
            hasattr(project, "remote_config")
            and project.remote_config.connection_mode == "trip"
        ):
            # TRIP: build tree via paramiko SFTP
            return _build_trip_file_tree(project)
        # SSHFS: mount and use standard Path ops (no git)
        return _build_remote_file_tree(project)

    from apps.infra.project_app.services.project_filesystem import (
        get_project_filesystem_manager,
    )

    manager = get_project_filesystem_manager(project.owner)
    project_path = manager.get_project_root_path(project)

    if not project_path or not project_path.exists():
        return None

    # Material grades: read once for the listing (a broken file grades all
    # confidential, so the tree shows what the AI gate will do).
    # They say which AI may receive a file, so only those who work in the
    # project see them: beside a public file, a visitor reads a lock as "closed".
    grade_rules = grades.rules_of(project_path)
    shows_grades = reader is None or project.can_edit(reader) or (
        reader.is_authenticated and project.has_member(reader)
    )

    git_statuses_raw = get_git_status(project_path)
    git_statuses = {k.rstrip("/"): v for k, v in git_statuses_raw.items()}

    # Track untracked directories
    untracked_dirs = set()
    for file_path, status_obj in git_statuses.items():
        if status_obj.status == "??":
            untracked_dirs.add(file_path)

    # Build directory change map
    dirs_with_changes = {}
    for file_path, status_obj in git_statuses.items():
        parts = file_path.split("/")
        for i in range(len(parts) - 1):
            dir_path = "/".join(parts[: i + 1])
            if dir_path not in dirs_with_changes:
                dirs_with_changes[dir_path] = {
                    "status": "M",
                    "staged": status_obj.staged,
                }
            elif status_obj.staged:
                dirs_with_changes[dir_path]["staged"] = True

    def get_inherited_untracked_status(rel_path_str):
        for untracked_dir in untracked_dirs:
            if (
                rel_path_str.startswith(untracked_dir + "/")
                or rel_path_str == untracked_dir
            ):
                return {"status": "??", "staged": False}
        return None

    def _build_tree(path, max_depth=10, current_depth=0):
        items = []
        try:
            safe_items = [
                item
                for item in path.iterdir()
                if resolve_repository_path(
                    project_path, str(item.relative_to(project_path))
                )
                is not None
            ]
            for item in sorted(
                safe_items, key=lambda x: (not x.is_dir(), x.name.lower())
            ):
                if not is_listed_name(item.name):
                    continue

                rel_path = item.relative_to(project_path)
                rel_path_str = str(rel_path)

                git_status = None
                if rel_path_str in git_statuses:
                    status_obj = git_statuses[rel_path_str]
                    git_status = {
                        "status": status_obj.status,
                        "staged": status_obj.staged,
                    }
                elif item.is_dir() and rel_path_str in dirs_with_changes:
                    git_status = dirs_with_changes[rel_path_str]
                else:
                    git_status = get_inherited_untracked_status(rel_path_str)

                try:
                    mtime = item.stat().st_mtime
                except OSError:
                    mtime = 0

                is_symlink = item.is_symlink()
                symlink_target = None
                if is_symlink:
                    try:
                        symlink_target = str(item.readlink())
                    except OSError:
                        pass

                item_data = {
                    "name": item.name,
                    "type": "directory" if item.is_dir() else "file",
                    "path": rel_path_str,
                    "git_status": git_status,
                    "mtime": mtime,
                    "is_symlink": is_symlink,
                }
                if shows_grades:
                    item_data["grade"] = grades.grade_under(
                        grade_rules, rel_path.as_posix(), folder=item.is_dir()
                    )
                if symlink_target:
                    item_data["symlink_target"] = symlink_target

                if item.is_dir() and current_depth < max_depth:
                    item_data["children"] = _build_tree(
                        item, max_depth, current_depth + 1
                    )

                items.append(item_data)
        except PermissionError:
            pass
        return items

    tree = _build_tree(project_path)

    # Add deleted files
    deleted_files = [
        (path, status) for path, status in git_statuses.items() if status.status == "D"
    ]

    def add_deleted_to_tree(tree_items, deleted_path, git_status_obj, parent_path=""):
        parts = deleted_path.split("/")
        if len(parts) == 1:
            file_name = parts[0]
            if not any(item["name"] == file_name for item in tree_items):
                tree_items.append(
                    {
                        "name": file_name,
                        "type": "file",
                        "path": deleted_path,
                        "git_status": {
                            "status": git_status_obj.status,
                            "staged": git_status_obj.staged,
                        },
                        "deleted": True,
                    }
                )
                tree_items.sort(
                    key=lambda x: (x["type"] != "directory", x["name"].lower())
                )
        else:
            dir_name = parts[0]
            remaining_path = "/".join(parts[1:])
            current_path = f"{parent_path}/{dir_name}" if parent_path else dir_name

            dir_item = None
            for item in tree_items:
                if item["name"] == dir_name and item["type"] == "directory":
                    dir_item = item
                    break

            if dir_item is None:
                dir_item = {
                    "name": dir_name,
                    "type": "directory",
                    "path": current_path,
                    "git_status": {
                        "status": "D",
                        "staged": git_status_obj.staged,
                    },
                    "children": [],
                }
                tree_items.append(dir_item)
                tree_items.sort(
                    key=lambda x: (x["type"] != "directory", x["name"].lower())
                )

            if "children" not in dir_item:
                dir_item["children"] = []

            add_deleted_to_tree(
                dir_item["children"], remaining_path, git_status_obj, current_path
            )

    for deleted_path, status in deleted_files:
        add_deleted_to_tree(tree, deleted_path, status)

    # Calculate git summary
    staged = 0
    modified = 0
    untracked = 0
    for _path, status_obj in git_statuses.items():
        if status_obj.staged:
            staged += 1
        elif status_obj.status == "??":
            untracked += 1
        else:
            modified += 1

    return {
        "success": True,
        "treeData": tree,
        "gitSummary": {"staged": staged, "modified": modified, "untracked": untracked},
    }


def _build_remote_file_tree(project) -> Optional[dict]:
    """Build file tree for remote SSHFS project via mounted path."""
    try:
        from apps.infra.project_app.services.project_service_manager import (
            ProjectServiceManager,
        )

        project_path = ProjectServiceManager(project).get_project_path()

        if not project_path or not project_path.exists():
            return None

        def _build_tree(path, max_depth=10, current_depth=0):
            items = []
            try:
                for item in sorted(
                    path.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())
                ):
                    if is_vcs_metadata(item):
                        continue
                    if item.name.startswith("."):
                        continue
                    if item.name in ["__pycache__", "node_modules", ".venv", "venv"]:
                        continue

                    rel_path_str = str(item.relative_to(project_path))
                    try:
                        mtime = item.stat().st_mtime
                    except OSError:
                        mtime = 0

                    item_data = {
                        "name": item.name,
                        "type": "directory" if item.is_dir() else "file",
                        "path": rel_path_str,
                        "git_status": None,
                        "mtime": mtime,
                        "is_symlink": item.is_symlink(),
                    }

                    if item.is_dir() and current_depth < max_depth:
                        item_data["children"] = _build_tree(
                            item, max_depth, current_depth + 1
                        )

                    items.append(item_data)
            except PermissionError:
                pass
            return items

        tree = _build_tree(project_path)
        return {
            "success": True,
            "treeData": tree,
            "gitSummary": {"staged": 0, "modified": 0, "untracked": 0},
        }
    except Exception as e:
        logger.error(f"Remote file tree error: {e}")
        return None


def _build_trip_file_tree(project) -> Optional[dict]:
    """Build file tree for TRIP project via paramiko SFTP."""
    try:
        from apps.infra.project_app.services.trip_backend import get_trip_backend

        backend = get_trip_backend(project)
        tree = backend.build_tree()
        return {
            "success": True,
            "treeData": tree,
            "gitSummary": {"staged": 0, "modified": 0, "untracked": 0},
        }
    except Exception as e:
        logger.error(f"TRIP file tree error: {e}")
        return None
