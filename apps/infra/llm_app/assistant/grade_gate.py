"""The pane's material-grade check before an app operation runs.

An app operation (``app_operations``) that names a project file or folder in
its arguments may send that material to the AI serving the turn: as the
operation's result, or through the app's own pipeline. Before it runs, every
argument that names an existing path inside the selected project is checked
against the turn's clearance (``ActionContext.clearance``, the serving
destination's own, so a fallback is held to its own). A path graded higher
refuses the call: nothing runs, and the model and the user are told why.

The Hub's own operations (package ``hub``) are not checked: they return a
file's path and metadata, never its content (``hub.files.get`` hands out a
signed link the model does not follow).

What it cannot see: an operation that reads materials it does not name (for
example "summarize every source"). The app checks those itself with
``project_app.services.grades.check`` before it sends them to an AI.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

from django.utils import translation

from apps.infra.project_app.services import grades
from apps.infra.project_app.services.filesystem.permissions import (
    resolve_repository_path,
)

#: Longest argument text taken for a path (longer texts are prose, not paths).
_MAX_PATH = 1024


def named_texts(value) -> Iterator[str]:
    """Every text in an operation's arguments (inside lists and objects too)."""
    if isinstance(value, str):
        if 0 < len(value) <= _MAX_PATH:
            yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from named_texts(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from named_texts(item)


def project_folder(project) -> Path | None:
    """The project's directory on this host, if it has one."""
    from apps.infra.project_app.views.repository.api.git_utils import (
        get_project_path,
    )

    root = get_project_path(project) if project is not None else None
    return Path(root).resolve() if root and Path(root).is_dir() else None


#: Packages whose operations never return a file's content.
CONTENT_FREE_PACKAGES = frozenset({"hub"})


def refusal(ctx, op, arguments: dict) -> grades.Refusal | None:
    """Why this call of *op* may not run for the turn's AI, or ``None`` when it may."""
    if getattr(op, "package", "") in CONTENT_FREE_PACKAGES:
        return None
    root = project_folder(ctx.project)
    if root is None:
        return None
    for text in named_texts(arguments):
        target = resolve_repository_path(root, text)
        if target is None or target == root or not target.exists():
            continue
        refused = grades.check(
            root, target.relative_to(root).as_posix(), ctx.clearance, ctx.destination
        )
        if refused is not None:
            return refused
    return None


def refused_result(refused: grades.Refusal) -> dict:
    """The operation's answer when the grade check refuses it."""
    return {
        "ok": False,
        "status": 403,
        "error": refused.message(translation.get_language()),
        "grade": refused.grade,
        "clearance": refused.clearance,
    }
