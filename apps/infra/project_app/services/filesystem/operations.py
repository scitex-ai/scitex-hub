"""
File operations for project filesystem.

This module handles file and directory operations (copy, move, delete, create).
"""

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from django.utils.text import slugify

from ...models import Project
from .paths import (
    ensure_directory,
    get_file_extension,
    get_project_root_path,
    get_subcategory,
)


def store_document(
    user, document, content: str, doc_type: str = "manuscripts"
) -> Tuple[bool, Optional[Path]]:
    """Store a document in the appropriate project directory."""
    try:
        from .paths import get_user_base_path

        base_path = get_user_base_path(user)

        if not document.project:
            # Store in temp if no project
            file_path = base_path / "temp" / f"{document.id}_{document.title}.txt"
        else:
            project_path = get_project_root_path(user, document.project)
            if not project_path:
                return False, None

            # Determine file extension based on document type
            extension = get_file_extension(document.document_type)
            filename = f"{slugify(document.title)}{extension}"
            file_path = project_path / "documents" / doc_type / filename

        # Ensure parent directory exists
        if not ensure_directory(file_path.parent):
            return False, None

        # Write content to file
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)

        # Update document model with file path
        from .paths import get_user_base_path

        base_path = get_user_base_path(user)
        document.file_location = str(file_path.relative_to(base_path))
        document.save()

        return True, file_path
    except Exception as e:
        print(f"Error storing document: {e}")
        return False, None


def store_file(
    user,
    project: Project,
    file_content: bytes,
    filename: str,
    category: str = "data",
) -> Tuple[bool, Optional[Path]]:
    """Store a file in the project directory."""
    try:
        project_path = get_project_root_path(user, project)
        if not project_path:
            return False, None

        # Determine subcategory based on file type
        subcategory = get_subcategory(filename, category)
        file_path = project_path / category / subcategory / filename

        # Ensure parent directory exists
        if not ensure_directory(file_path.parent):
            return False, None

        # Write file content
        with open(file_path, "wb") as f:
            f.write(file_content)

        return True, file_path
    except Exception as e:
        print(f"Error storing file: {e}")
        return False, None


def list_project_files(
    user, project: Project, category: Optional[str] = None
) -> List[Dict]:
    """List files in a project directory."""
    try:
        project_path = get_project_root_path(user, project)
        if not project_path or not project_path.exists():
            return []

        files = []
        search_path = project_path / category if category else project_path

        for file_path in search_path.rglob("*"):
            if file_path.is_file():
                stat = file_path.stat()
                files.append(
                    {
                        "name": file_path.name,
                        "path": str(file_path.relative_to(project_path)),
                        "size": stat.st_size,
                        "modified": datetime.fromtimestamp(stat.st_mtime),
                        "category": (
                            file_path.parent.parent.name
                            if file_path.parent.parent != project_path
                            else "root"
                        ),
                        "subcategory": (
                            file_path.parent.name
                            if file_path.parent != project_path
                            else ""
                        ),
                    }
                )

        return sorted(files, key=lambda x: x["modified"], reverse=True)
    except Exception as e:
        print(f"Error listing project files: {e}")
        return []


def get_project_structure(user, project: Project) -> Dict:
    """Get the complete directory structure for a project."""
    try:
        project_path = get_project_root_path(user, project)
        if not project_path or not project_path.exists():
            return {}

        def build_tree(path: Path) -> Dict:
            tree = {
                "name": path.name,
                "type": "directory" if path.is_dir() else "file",
                "path": str(path.relative_to(project_path)),
                "children": [],
            }

            if path.is_dir():
                for child in sorted(path.iterdir()):
                    tree["children"].append(build_tree(child))
            else:
                stat = path.stat()
                tree.update(
                    {
                        "size": stat.st_size,
                        "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                    }
                )

            return tree

        return build_tree(project_path)
    except Exception as e:
        print(f"Error getting project structure: {e}")
        return {}


def is_single_path_segment(name: str) -> bool:
    """True when ``name`` names one directory entry: no separator, not . or .."""
    if not name or name in (".", ".."):
        return False
    return not any(c in name for c in ("/", "\\", "\x00"))


def remove_project_tree(base: Path, slug: str) -> Optional[Path]:
    """Remove the working tree ``base/slug`` and nothing else.

    ``base`` is the owner's project root (``.../proj``). Returns the removed
    path, or None when there was nothing to remove. Raises ValueError, without
    touching the disk, when ``slug`` is not one plain path segment or the
    entry does not resolve to a direct child of ``base``.

    A symlink at ``base/slug`` is unlinked, never followed, and
    ``shutil.rmtree`` removes symlinks inside the tree without following them.
    """
    if not is_single_path_segment(slug):
        raise ValueError(f"refusing to remove {slug!r}: not a single path segment")
    base = Path(base)
    target = base / slug
    if target.is_symlink():
        target.unlink()
        return target
    if not target.exists():
        return None
    real_base = base.resolve()
    real_target = target.resolve()
    if real_target.parent != real_base or real_target.name != slug:
        raise ValueError(f"refusing to remove {target}: outside {base}")
    if not real_target.is_dir():
        raise ValueError(f"refusing to remove {target}: not a directory")
    shutil.rmtree(real_target)
    if real_target.exists():
        raise OSError(f"{real_target} still exists after removal")
    return real_target


def delete_project_directory(user, project: Project) -> bool:
    """Delete ``project``'s working tree; ``user`` is kept for callers only."""
    from .paths import get_project_base_path

    try:
        remove_project_tree(get_project_base_path(project), project.slug)
        return True
    except Exception as e:
        print(f"Error deleting project directory: {e}")
        return False


def get_storage_usage(user) -> Dict:
    """Get storage usage statistics for the user."""
    try:
        from .paths import get_user_base_path

        base_path = get_user_base_path(user)

        if not base_path.exists():
            return {"total_size": 0, "project_count": 0, "file_count": 0}

        total_size = 0
        file_count = 0

        for file_path in base_path.rglob("*"):
            if file_path.is_file():
                total_size += file_path.stat().st_size
                file_count += 1

        # Count projects directly under base_path
        project_count = len(
            [
                p
                for p in base_path.iterdir()
                if p.is_dir() and not p.name.startswith(".")
            ]
        )

        return {
            "total_size": total_size,
            "total_size_mb": round(total_size / (1024 * 1024), 2),
            "project_count": project_count,
            "file_count": file_count,
        }
    except Exception as e:
        print(f"Error getting storage usage: {e}")
        return {"total_size": 0, "project_count": 0, "file_count": 0}
