"""A file the virus scan found something in stays with the project's members.

A file with a finding is not given to other people. Every place that gives a project's file to someone
asks here: :func:`may_give` for one file, :func:`kept_from` for a whole project.

A finding counts as long as there is a file at its path, changed or not: only
``services.file_scan`` removes it, when a new scan finds the file clean or the
file is gone.

There is a gap. A file that was moved to another path inside the project is a
new file there, and is given out until the next scan. Projects with a finding
are scanned first, so that is normally one run (ten minutes).
"""

from __future__ import annotations

import os

from django.conf import settings
from django.utils.translation import gettext_lazy as _

from ..models import FileFinding, FileScan
from .filesystem.paths import get_project_root_path
from .filesystem.permissions import is_project_member

KEPT_MESSAGE = _(
    "A virus scan found something in this file. "
    "The members of the project can still open it; the public cannot."
)


def findings_of(project) -> list[FileFinding]:
    """The findings whose file is there, each with ``target``, its real path."""
    rows = list(FileFinding.objects.filter(project_id=project.pk))
    root = get_project_root_path(project.owner, project) if rows else None
    if root is None:
        return []
    root = os.path.realpath(root)
    current = []
    for row in rows:
        path = os.path.join(root, row.path)
        if os.path.lexists(path):
            row.target = os.path.realpath(path)
            current.append(row)
    return current


def too_large_to_scan(project) -> int:
    """How many files the scan left out because they are over its size limit."""
    if not settings.SCITEX_HUB_FILE_SCAN_ENABLED:
        return 0
    row = FileScan.objects.filter(project_id=project.pk).first()
    return sum(bool(n.get("large")) for n in row.not_scanned.values()) if row else 0


def finding_in(project, path) -> FileFinding | None:
    """The current finding in the file at *path* (a link counts as its target)."""
    target = os.path.realpath(path)
    return next((f for f in findings_of(project) if f.target == target), None)


def may_give(user, project, path) -> bool:
    """Whether the project's file at *path* may be given to *user*.

    Only about findings: whether *user* may read the project is asked before.
    """
    return finding_in(project, path) is None or is_project_member(user, project)


def kept_from(user, project) -> list[FileFinding]:
    """The files of *project* that must not be given to *user*."""
    found = findings_of(project)
    return [] if found and is_project_member(user, project) else found


def without(kept: list[FileFinding]) -> list[str]:
    """Git path arguments (after ``--``) that leave the kept files out."""
    return [f":(exclude,literal){finding.path}" for finding in kept]


# EOF
