"""
Permission checks for project filesystem operations.

This module handles all permission-related validation.
"""

import errno
import os
import posixpath
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from django.contrib.auth.models import User

from config.data_roots import user_data_dir

from ...models import Project

#: ``CVS`` is not here: "CVs" is an ordinary folder (:func:`is_vcs_metadata`).
VCS_METADATA_COMPONENTS = frozenset({".git", ".hg", ".svn", ".bzr", "_darcs"})

#: Characters a Mac's HFS+ leaves out when it compares names (as git's own check).
_LEFT_OUT = dict.fromkeys(
    [*range(0x200C, 0x2010), *range(0x202A, 0x202F), *range(0x206A, 0x2070), 0xFEFF]
)


def is_vcs_metadata_name(name: str) -> bool:
    """Whether *name* is VCS metadata on some disk a clone may land on.

    Windows drops dots and spaces at the end and what follows a colon, and it
    also knows ``.git`` as ``git~1``. A Mac ignores case and some characters.
    """
    name = name.translate(_LEFT_OUT).casefold().partition(":")[0].rstrip(". ")
    if name in VCS_METADATA_COMPONENTS:
        return True
    stem, _tilde, number = name.partition("~")
    return number.isdigit() and f".{stem}" in VCS_METADATA_COMPONENTS


def _is_cvs_folder(folder: str) -> bool:
    """A folder ``CVS``, spelled so, with the two files CVS keeps in each."""
    return os.path.basename(folder) == "CVS" and all(
        os.path.isfile(os.path.join(folder, name)) for name in ("Entries", "Root")
    )


def _in_cvs_folder(root: str, place: str) -> bool:
    """Whether *place* in *root* is a CVS folder or lies in one.

    Nothing outside *root* is looked at: the answer would tell what is there.
    """
    place = os.path.normpath(place)
    if not place.startswith(root + os.sep):
        return False
    while len(place) > len(root):
        if _is_cvs_folder(place):
            return True
        place = os.path.dirname(place)
    return False


def is_vcs_metadata(entry: Path) -> bool:
    """Whether a listing leaves out *entry*: it is version control metadata."""
    return entry.name.casefold() in VCS_METADATA_COMPONENTS or _is_cvs_folder(
        os.fspath(entry)
    )


def names_vcs_metadata(path) -> bool:
    """Whether a part of *path* is VCS metadata (:func:`is_vcs_metadata_name`)."""
    return any(
        is_vcs_metadata_name(part) for part in str(path).replace("\\", "/").split("/")
    )


def in_vcs_metadata(root, path) -> bool:
    """Whether *path* in *root* is VCS metadata or lies inside it.

    In every spelling some system takes for it, and also through a link in the
    project. Whether the path stays in *root* is asked elsewhere.
    """
    if names_vcs_metadata(path):
        return True
    if "\0" in str(path):
        return False
    root = os.path.realpath(root)
    given = os.path.join(root, str(path))
    real = os.path.realpath(given)
    if not real.startswith(root + os.sep):
        return False
    return (
        names_vcs_metadata(real[len(root) :])
        or _in_cvs_folder(root, real)
        or _in_cvs_folder(root, given)
    )


def canonical_repository_relative_path(value: str) -> PurePosixPath | None:
    """Canonicalize an untrusted repository path and deny VCS metadata.

    URL decoding is repeated to close double-encoding bypasses. Backslashes are
    treated as separators as a conservative cross-platform rule. ``None`` is
    deliberately the only rejection result so callers can answer a uniform 404.
    """
    decoded = str(value or "")
    for _ in range(5):
        next_value = unquote(decoded)
        if next_value == decoded:
            break
        decoded = next_value
    if "\x00" in decoded:
        return None
    decoded = decoded.replace("\\", "/")
    raw_parts = [part for part in decoded.split("/") if part not in ("", ".")]
    if decoded.startswith("/") or ".." in raw_parts:
        return None
    normalized = posixpath.normpath(decoded)
    if normalized in ("", ".") or normalized.startswith("../"):
        return None
    path = PurePosixPath(normalized)
    if any(part.casefold() in VCS_METADATA_COMPONENTS for part in path.parts):
        return None
    return path


def resolve_repository_path(project_path: Path, value: str) -> Path | None:
    """Resolve a browser path inside a repository without crossing VCS metadata."""
    relative = canonical_repository_relative_path(value)
    if relative is None:
        return None
    try:
        root = Path(project_path).resolve()
        target = (root / Path(*relative.parts)).resolve()
        resolved_relative = target.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return None
    try:
        target.lstat()
    except OSError as exc:
        # A sentence, not a path: no file can have this name.
        if exc.errno == errno.ENAMETOOLONG:
            return None
    if any(
        part.casefold() in VCS_METADATA_COMPONENTS for part in resolved_relative.parts
    ):
        return None
    if _in_cvs_folder(str(root), str(root / relative)) or _in_cvs_folder(
        str(root), str(target)
    ):
        return None
    return target


def is_hidden_repository_path(relative: PurePosixPath | str) -> bool:
    """True when any component of a repository-relative path starts with '.'.

    Hidden files (``.mcp.json``, ``.agents/``, ``.claude/``, ``.envrc`` ...)
    hold per-user tool configuration that is not part of what a project
    publishes, even when the project itself is public.
    """
    return any(part.startswith(".") for part in PurePosixPath(relative).parts)


def is_project_member(user, project: Project) -> bool:
    """Owner or collaborator: the readers allowed to see hidden paths."""
    if not getattr(user, "is_authenticated", False):
        return False
    if project.owner_id == user.pk:
        return True
    from apps.infra.project_app.models.repository.project import active_membership_q

    # An expired time-boxed (guest) membership grants nothing.
    return project.memberships.filter(active_membership_q(), user_id=user.pk).exists()


def get_user_data_root(user: User) -> Path:
    """Return the root data directory for a user (their filesystem jail)."""
    return user_data_dir(str(user.username))


def can_access_project(user: User, project: Project) -> bool:
    """Check if user has access to a project."""
    return project.owner == user or is_project_member(user, project)


def can_modify_project(user: User, project: Project) -> bool:
    """Check if user can modify a project."""
    return project.owner == user


def can_delete_project(user: User, project: Project) -> bool:
    """Check if user can delete a project."""
    return project.can_manage(user)


def validate_path_in_project(project_path: Path, target_path: Path) -> bool:
    """
    Validate that a path is within the project directory.

    Component-wise containment via ``Path.relative_to``, NOT a string prefix
    match. A prefix match is not containment: ``project_path`` ``.../proj`` is a
    string prefix of the sibling ``.../proj-secret``, so ``startswith`` would
    admit ``project_path / "../proj-secret/x"`` and leak into another project.
    ``relative_to`` compares path COMPONENTS, so the sibling is rejected.
    Returns False only on ValueError/OSError (target outside, or unresolvable).
    """
    try:
        target_path.resolve().relative_to(project_path.resolve())
        return True
    except (ValueError, OSError):
        return False


def validate_remote_path_in_root(remote_root: str, full_path: str) -> bool:
    """
    Validate that a REMOTE (SSH/SFTP) path is contained within remote_root.

    Component-wise containment on POSIX path *syntax*, mirroring
    validate_path_in_project's contract (returns False only on ValueError).

    Deliberately does NOT call Path.resolve(): the path lives on a remote
    host, so resolving it against the local container filesystem would be
    meaningless and actively wrong.

    LIMITATION: posixpath.normpath cannot collapse symlinks on the remote
    host, so this confines path syntax only -- a symlink planted inside
    remote_root that points elsewhere still escapes. Fully closing that
    requires an SFTP-side realpath() per access (a round trip). Recorded as
    an operator decision.
    """
    import posixpath
    from pathlib import PurePosixPath

    try:
        PurePosixPath(posixpath.normpath(full_path)).relative_to(
            PurePosixPath(posixpath.normpath(remote_root))
        )
        return True
    except ValueError:
        return False


def validate_path_in_user_jail(user: User, target_path: Path) -> bool:
    """
    Validate that a path stays within the user's own data directory.

    Use this wherever a user-supplied or derived path must not escape their jail.
    """
    return validate_path_in_project(get_user_data_root(user), target_path)
