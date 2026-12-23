#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/project/_files.py
"""A project's files over the Hub's v1 API, one call per ``hub.files.*`` operation.

The same operations the web file tree and the hosted MCP tools
(``hub_files_*``) use, so a script or an agent outside the browser works on
the same files with the same checks (paths stay inside the project; writes
need write access)::

    from scitex_hub.project import file_list, file_create, file_move

    file_list("my-project", prefix="data")          # entries of data/
    file_create("my-project", "notes/todo.md", content="- read\\n")
    file_move("my-project", "notes/todo.md", "notes/done.md")

``ref`` names the project as ``owner/slug``, a bare slug of one of the
caller's own projects, or ``prj_<uid>``. Paths are project-relative with
``/``; the v1 item id writes ``/`` as ``~`` (:func:`file_id`). Errors are
:class:`scitex_hub._v1.HubApiError`.
"""

from __future__ import annotations

from typing import Callable, Optional

from .. import _v1


def file_id(path: str) -> str:
    """The v1 ``file_id`` of a project-relative path (``a/b.csv`` -> ``a~b.csv``)."""
    return path.strip().strip("/").replace("/", "~")


def project_handle(ref: str, *, call_fn: Optional[Callable] = None) -> str:
    """The ``owner/slug`` handle the ``project`` field of ``hub.files.*`` takes."""
    from . import project_get

    ref = ref.strip().strip("/")
    if "/" in ref:
        return ref
    return project_get(ref, call_fn=call_fn)["handle"]


def _call(call_fn: Optional[Callable]) -> Callable:
    return call_fn if call_fn is not None else _v1.call_data


def file_list(
    ref: str,
    *,
    prefix: Optional[str] = None,
    recursive: bool = False,
    limit: Optional[int] = None,
    call_fn: Optional[Callable] = None,
) -> list[dict]:
    """Entries of a project directory (the root by default), sorted by path.

    Each entry has ``id``, ``path``, ``kind`` (``file`` or ``directory``),
    ``size_bytes`` (``None`` for a directory) and ``updated_at``. ``recursive=True`` includes subdirectories' entries.
    """
    params = {
        "project": project_handle(ref, call_fn=call_fn),
        "prefix": prefix or None,
        "recursive": recursive or None,
    }
    if call_fn is not None:
        return call_fn("hub.files.list", limit=limit, **params)
    return _v1.call_all("hub.files.list", limit=limit, **params)


def file_get(ref: str, path: str, *, call_fn: Optional[Callable] = None) -> dict:
    """A file's metadata and a 15-minute signed ``download_url``."""
    return _call(call_fn)(
        "hub.files.get",
        project=project_handle(ref, call_fn=call_fn),
        file_id=file_id(path),
    )


def file_create(
    ref: str,
    path: str,
    *,
    content: Optional[str] = None,
    directory: bool = False,
    call_fn: Optional[Callable] = None,
) -> dict:
    """Create a file (optionally with UTF-8 ``content``) or, with ``directory``, a folder.

    Refused (409) if ``path`` already exists.
    """
    if directory and content:
        raise ValueError("a directory has no content")
    return _call(call_fn)(
        "hub.files.create",
        project=project_handle(ref, call_fn=call_fn),
        path=path,
        kind="directory" if directory else "file",
        content=content,
    )


def file_update(
    ref: str, path: str, content: str, *, call_fn: Optional[Callable] = None
) -> dict:
    """Replace an existing file's content with UTF-8 text."""
    return _call(call_fn)(
        "hub.files.update",
        project=project_handle(ref, call_fn=call_fn),
        file_id=file_id(path),
        content=content,
    )


def file_delete(ref: str, path: str, *, call_fn: Optional[Callable] = None) -> bool:
    """Delete a file, or a directory with its contents. True once deleted."""
    _call(call_fn)(
        "hub.files.delete",
        project=project_handle(ref, call_fn=call_fn),
        file_id=file_id(path),
    )
    return True


def file_move(
    ref: str, path: str, to_path: str, *, call_fn: Optional[Callable] = None
) -> dict:
    """Move (or rename) a file or directory to ``to_path`` (refused if it exists)."""
    return _call(call_fn)(
        "hub.files.move",
        project=project_handle(ref, call_fn=call_fn),
        file_id=file_id(path),
        to_path=to_path,
    )


def file_copy(
    ref: str, path: str, to_path: str, *, call_fn: Optional[Callable] = None
) -> dict:
    """Copy a file or directory to ``to_path`` (refused if it exists)."""
    return _call(call_fn)(
        "hub.files.copy",
        project=project_handle(ref, call_fn=call_fn),
        file_id=file_id(path),
        to_path=to_path,
    )


def file_grade(
    ref: str, path: str, grade: str, *, call_fn: Optional[Callable] = None
) -> dict:
    """Set a file's or folder's material grade, a level of that Hub.

    ``public``, ``internal`` or ``confidential`` unless the Hub has its own.
    The grade decides which AI may receive it (``.scitex/grades.yaml``; for a
    folder, everything inside it). Refused (409) while the project's grades
    file does not validate.
    """
    return _call(call_fn)(
        "hub.files.grade",
        project=project_handle(ref, call_fn=call_fn),
        file_id=file_id(path),
        grade=grade,
    )


__all__ = [
    "file_copy",
    "file_grade",
    "file_create",
    "file_delete",
    "file_get",
    "file_id",
    "file_list",
    "file_move",
    "file_update",
    "project_handle",
]

# EOF
