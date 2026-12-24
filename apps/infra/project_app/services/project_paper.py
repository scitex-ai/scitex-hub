"""The paper of a project, for the top of its page: title, last PDF, the way to it."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from .file_findings import may_give
from .filesystem.permissions import is_project_member, resolve_repository_path
from .guest_access import is_guest
from .writer_workspace_layout import get_compiled_pdf_path, get_writer_workspace_path

#: The title a new paper has until somebody gives it one.
_TEMPLATE_TITLE = "Your Manuscript Title Here"
#: What a person writes; the rest of the folder is made by a compile.
_WRITTEN = (
    "00_shared/title.tex",
    "00_shared/authors.tex",
    "00_shared/keywords.tex",
    "01_manuscript/contents/*.tex",
    "01_manuscript/contents/figures/caption_and_media/*.tex",
)


def paper_of(project, user) -> dict | None:
    """What *user* may see of the project's paper; ``None`` without one.

    A paper has a title of its own, or a PDF of the whole. The way into Writer is
    there for who may write in it, which a guest account may not. Writer keeps the
    paper in a hidden folder, which a project shows to its members only.
    """
    if not is_project_member(user, project):
        return None
    if getattr(project, "project_type", "local") == "remote" or project.is_app:
        return None
    root = project.get_local_path()
    if not root:
        return None
    root = Path(root)
    workspace = get_writer_workspace_path(root)
    title = _title(_inside(root, workspace / "00_shared/title.tex"))
    pdf = _inside(root, get_compiled_pdf_path(root))
    made = _changed(pdf) if pdf and may_give(user, project, pdf) else 0.0
    if not title and not made:
        return None
    home = f"/{project.owner.username}/{project.slug}"
    writes = project.can_edit(user) and not is_guest(user)
    address = f"{home}/blob/{_relative(root, get_compiled_pdf_path(root))}"
    return {
        "title": title,
        "pdf": address if made else "",
        "made": datetime.fromtimestamp(made, tz=timezone.utc) if made else None,
        "older": bool(made) and _last_written(root, workspace) > made,
        "writer": f"/apps/writer/?project={home[1:]}" if writes else "",
    }


def _relative(root: Path, path) -> str:
    return Path(path).relative_to(root).as_posix()


def _inside(root: Path, path) -> Path | None:
    """The real file at *path* when it lies in the project."""
    target = resolve_repository_path(root, _relative(root, path))
    return target if target is not None and target.is_file() else None


def _changed(path: Path) -> float:
    try:
        info = path.stat()
    except OSError:
        return 0.0
    return info.st_mtime if info.st_size else 0.0


def _last_written(root: Path, workspace: Path) -> float:
    found = [path for pattern in _WRITTEN for path in workspace.glob(pattern)]
    inside = (_inside(root, path) for path in found)
    return max((_changed(path) for path in inside if path), default=0.0)


def _title(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        source = path.read_text(encoding="utf-8", errors="replace")[:20_000]
    except OSError:
        return ""
    source = re.sub(r"(?<!\\)%.*", "", source)
    start = re.search(r"\\newcommand\s*{\\scitexmanuscripttitle}\s*{", source)
    start = start or re.search(r"\\title\s*{", source)
    if start is None:
        return ""
    title = _plain(_group(source[start.end() :]))
    return "" if title == _TEMPLATE_TITLE else title


def _group(text: str) -> str:
    """*text* up to the brace that closes the one before it."""
    depth = 1
    for at, sign in enumerate(text):
        if at and text[at - 1] == "\\":
            continue
        depth += {"{": 1, "}": -1}.get(sign, 0)
        if not depth:
            return text[:at]
    return ""


def _plain(text: str) -> str:
    """LaTeX as words: no commands, no braces, one line."""
    text = re.sub(r"\\\\(\[[^\]]*\])?", " ", text)
    text = re.sub(r"\\([%&_#$])", r"\1", text)
    text = re.sub(r"\\[a-zA-Z]+\*?\s*", "", text)
    return " ".join(re.sub(r"[{}~]", " ", text).split())
