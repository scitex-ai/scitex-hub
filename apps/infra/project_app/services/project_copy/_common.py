"""Shared pieces of a project copy: the refusal, path containment, the tree scan."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from ...models import Project
from ..file_findings import kept_from
from ..project_creation import user_project_path

_CHUNK = 1024 * 1024
_SKIPPED_CAP = 200
_PROGRESS_EVERY_SECONDS = 1.0
_GIT_TIMEOUT = 60 * 30
GIB = 1024**3


class CopyRefused(Exception):
    """A copy that must not start; ``str()`` is safe to show the actor."""


@dataclass(frozen=True)
class _Entry:
    relative: str  # POSIX path relative to the project root
    kind: str  # "dir" | "file" | "symlink"
    size: int = 0
    link: str = ""  # symlink text, for kind == "symlink"


def _source_root(project: Project) -> Path:
    if project.is_org_owned or getattr(project, "project_type", "local") != "local":
        raise CopyRefused("Only a personal project stored on the Hub can be copied.")
    root = user_project_path(project.owner, project.slug)
    if not root.is_dir() or root.is_symlink():
        raise CopyRefused("This project has no files on the Hub to copy yet.")
    return root


def check_findings(project: Project, target_owner) -> None:
    """A file with a virus finding stays with the members, in the history too."""
    kept = kept_from(target_owner, project)
    if kept:
        names = ", ".join(finding.shown_path for finding in kept[:5])
        raise CopyRefused(
            "The virus scan found something in this project, so it cannot be "
            "copied to another account. Delete these files, or replace them "
            f"with clean ones and wait for the next scan: {names}"
        )


def _contained(base: Path, candidate: Path) -> Path:
    """``candidate`` normalised, if it lies strictly under ``base``; else raise.

    Every path this module writes or reads goes through here, so no name (a
    project name, a file name in the tree) can address anything outside the
    directory it belongs to.
    """
    root = os.path.normpath(str(base))
    path = os.path.normpath(str(candidate))
    if not path.startswith(root + os.sep):
        raise CopyRefused("A path in this project cannot be copied safely.")
    return Path(path)


def _inside(root: Path, candidate: Path) -> bool:
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True


def scan(root: Path) -> tuple[list[_Entry], list[dict]]:
    """Every entry the copy will make under ``root`` (no ``.git``), and the skips.

    Never follows a symlink; ``root`` itself must be a real directory.
    """
    entries: list[_Entry] = []
    skipped: list[dict] = []
    resolved_root = root.resolve()
    for base, dirs, names in os.walk(root, followlinks=False):
        here = Path(base)
        rel_here = here.relative_to(root)
        keep = []
        for name in sorted(dirs):
            path = here / name
            rel = (rel_here / name).as_posix()
            if name == ".git":
                if rel_here.parts:  # a nested repository's metadata
                    skipped.append({"path": rel, "reason": "nested repository data"})
                continue
            if path.is_symlink():
                _add_symlink(entries, skipped, root, resolved_root, path, rel)
                continue
            entries.append(_Entry(rel, "dir"))
            keep.append(name)
        dirs[:] = keep
        for name in sorted(names):
            path = here / name
            rel = (rel_here / name).as_posix()
            if not rel_here.parts and name == ".git":
                skipped.append({"path": rel, "reason": "git file (worktree link)"})
                continue
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                _add_symlink(entries, skipped, root, resolved_root, path, rel)
            elif stat.S_ISREG(info.st_mode):
                entries.append(_Entry(rel, "file", info.st_size))
            else:
                skipped.append({"path": rel, "reason": "not a regular file"})
    return entries, skipped


def _add_symlink(entries, skipped, root, resolved_root, path: Path, rel: str) -> None:
    link = os.readlink(path)
    target = (path.parent / link).resolve()
    if (
        os.path.isabs(link)
        or not _inside(resolved_root, target)
        or ".git" in target.relative_to(resolved_root).parts
    ):
        skipped.append({"path": rel, "reason": "symlink leaving the project"})
        return
    entries.append(_Entry(rel, "symlink", link=link))


def _tree_bytes(path: Path) -> int:
    total = 0
    for base, _dirs, names in os.walk(path, followlinks=False):
        for name in names:
            try:
                info = os.lstat(os.path.join(base, name))
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


