"""``hub/files``: a project's files over /api/v1/hub/files (rows #15, #17-#20, #25-#27).

Metadata and small text edits are JSON; bytes go through signed URLs
(decision §6 "Files", see ``_transfer``):

* ``GET    /api/v1/hub/files?project=&prefix=&recursive=``  list a directory
* ``GET    /api/v1/hub/files/{file_id}``          metadata, ``content`` (the
  text of a small text file) and ``download_url``
* ``POST   /api/v1/hub/files``                    create a file or directory
* ``PATCH  /api/v1/hub/files/{file_id}``          replace a file's UTF-8 text
* ``DELETE /api/v1/hub/files/{file_id}``          delete (204)
* ``POST   /api/v1/hub/files/{file_id}/move``     move to ``to_path``
* ``POST   /api/v1/hub/files/{file_id}/copy``     copy to ``to_path``

``file_id`` is the project-relative path with ``/`` written as ``~``
(``data/raw.csv`` → ``data~raw.csv``, API-F004). Request parameters that name
a path (``path``, ``prefix``, ``to_path``) take ordinary ``/`` paths.

Paths resolve through the repository barrier
(``resolve_repository_path``): no ``..``, no absolute path, no VCS metadata,
no symlink out of the project. A path that fails it is a 404 as an id and a
400 ``hub.invalid_path`` as a parameter. Listings apply the workspace file
tree's rule (``file_tree_builder.is_listed_name``): hidden dot-entries and
tool directories are not listed; a project member may still address them.
Writes of new bytes pass the Hub's storage gate first.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.project_app.services import grades
from apps.infra.project_app.services.file_findings import KEPT_MESSAGE, may_give
from apps.infra.project_app.services.file_tree_builder import is_listed_name
from apps.infra.project_app.services.filesystem.permissions import (
    canonical_repository_relative_path,
    in_vcs_metadata,
    resolve_repository_path,
)
from apps.infra.project_app.services.placing_files import copy_new, move_new
from apps.infra.project_app.services.project_scope import find_accessible_project

from . import _full_rights, _transfer
from ._common import full_address, not_found, rfc3339, user_of
from ._file_text import MAX_TEXT_BYTES, text_of

_H = __name__

#: Said with every operation that takes one.
_FILE_ID = "file_id is the path with ~ for / (data~raw.csv)"
_INVALID_PATH = ApiError("hub.invalid_path", 400, "The path is not inside the project")
_EXISTS = ApiError("hub.file_exists", 409, "Something already exists at that path")
_NOT_A_FILE = ApiError("hub.not_a_file", 422, "The path is a directory")
_TO_PATH = (ApiField("to_path", "string", True, "Target project-relative path"),)
_GRADES_BROKEN = ApiError(
    "hub.grades_file_invalid", 409, "The project's grades file does not validate"
)

#: All but ``grade``, which names the host's levels (:func:`operations`).
_OPERATIONS = (
    ApiOperation(
        "hub",
        "files",
        "list",
        f"{_H}:list_files",
        summary=(
            "Entries of a project directory, sorted by path. An entry's id is the "
            "file_id of the other calls. grade: which AI may receive a file; a "
            "folder shows the highest grade inside it, and each file's own counts"
        ),
        params=(
            ApiField("prefix", "string", False, "Directory to list, or one file; default the root"),
            ApiField("recursive", "boolean", False, "Include subdirectories' entries"),
        ),
        project_scoped=True,
        paginated=True,
        default_limit=100,
        max_limit=200,
        errors=(_INVALID_PATH,),
    ),
    ApiOperation(
        "hub",
        "files",
        "get",
        f"{_H}:get_file",
        summary=(
            "Read a file: the text of a small text file (content), its metadata "
            f"and a 15-minute signed download_url; {_FILE_ID}"
        ),
        project_scoped=True,
    ),
    ApiOperation(
        "hub",
        "files",
        "create",
        f"{_H}:create_file",
        summary="Create a file (optional UTF-8 content) or a directory",
        params=(
            ApiField("path", "string", True, "Project-relative path"),
            ApiField(
                "kind",
                "string",
                False,
                "file (default) or directory",
                enum=("file", "directory"),
            ),
            ApiField("content", "string", False, "UTF-8 text of a new file"),
        ),
        project_scoped=True,
        errors=(_INVALID_PATH, _EXISTS, _full_rights.ERROR),
    ),
    ApiOperation(
        "hub",
        "files",
        "update",
        f"{_H}:update_file",
        summary=f"Replace a file's content with UTF-8 text; {_FILE_ID}",
        params=(ApiField("content", "string", True, "The new UTF-8 text"),),
        project_scoped=True,
        errors=(_NOT_A_FILE, _full_rights.ERROR),
    ),
    ApiOperation(
        "hub",
        "files",
        "delete",
        f"{_H}:delete_file",
        summary=f"Delete a file or a directory with its contents; {_FILE_ID}",
        project_scoped=True,
        errors=(_full_rights.ERROR,),
    ),
    ApiOperation(
        "hub",
        "files",
        "move",
        f"{_H}:move_file",
        item=True,
        summary=f"Move a file or directory to to_path; {_FILE_ID}",
        params=_TO_PATH,
        project_scoped=True,
        errors=(_INVALID_PATH, _EXISTS, _full_rights.ERROR),
    ),
    ApiOperation(
        "hub",
        "files",
        "copy",
        f"{_H}:copy_file",
        item=True,
        summary=f"Copy a file or directory to to_path; {_FILE_ID}",
        params=_TO_PATH,
        project_scoped=True,
        errors=(_INVALID_PATH, _EXISTS, _full_rights.ERROR),
    ),
)


def grade_choices() -> tuple[tuple[str, str], ...]:
    """``(id, what the API says of it)`` of each level of this host, lowest first.

    The host's own name follows an id it differs from, so that an AI told
    "staff only" finds the level.
    """
    named = [(level.id, level.name("en")) for level in grades.levels()]
    return tuple((i, i if name == i else f"{i} ({name})") for i, name in named)


def _grade_operation() -> ApiOperation:
    ids, texts = zip(*grade_choices())
    return ApiOperation(
        "hub",
        "files",
        "grade",
        f"{_H}:grade_file",
        item=True,
        summary=(
            "Set a file's or folder's material grade (which AI may receive it): "
            + " < ".join(ids)
            + f"; {_FILE_ID}"
        ),
        params=(
            ApiField(
                "grade",
                "string",
                True,
                f"{', '.join(texts[:-1])} or {texts[-1]}",
                enum=ids,
            ),
        ),
        project_scoped=True,
        errors=(_GRADES_BROKEN, _full_rights.ERROR),
    )


def operations() -> tuple[ApiOperation, ...]:
    """The file operations, with the levels in force now."""
    return (*_OPERATIONS, _grade_operation())


# --------------------------------------------------------------------------
# ids and paths
# --------------------------------------------------------------------------


def file_id(relative: str) -> str:
    """The API id of a project-relative path (``/`` → ``~``)."""
    return relative.replace("/", "~")


def _root(call) -> Path:
    return Path(call.project.root).resolve()


def _relative(call, target: Path) -> str:
    return target.relative_to(_root(call)).as_posix()


def resolve(call, value: str, *, param: str | None = None) -> Path:
    """The resolved path ``value`` names inside the project, or a problem.

    ``param`` names the request field (400 ``hub.invalid_path``); without it
    ``value`` is an item id and a bad one is 404.
    """
    relative = canonical_repository_relative_path(value or "")
    target = None
    if relative is not None:
        target = resolve_repository_path(_root(call), relative.as_posix())
    if target is None or target == _root(call):
        if param is None:
            raise not_found()
        raise ApiProblem(
            400,
            "hub.invalid_path",
            f"{param} must be a path inside the project",
            errors=[{"field": param, "code": "invalid", "message": str(value)}],
        )
    return target


def _item(call) -> Path:
    target = resolve(call, (call.id or "").replace("~", "/"))
    if not os.path.lexists(target):
        raise not_found()
    return target


def resolve_change(call, value: str, *, param: str | None = None) -> Path:
    """:func:`resolve` for a change: no spelling of ``.git`` on any system."""
    target = resolve(call, value, param=param)
    if not in_vcs_metadata(_root(call), value):
        return target
    if param is None:
        raise not_found()
    raise ApiProblem(
        400,
        "hub.invalid_path",
        f"{param} must not be version control metadata",
        errors=[{"field": param, "code": "invalid", "message": str(value)}],
    )


def _source(call) -> Path:
    """The item that is changed, moved, copied or deleted."""
    resolve_change(call, (call.id or "").replace("~", "/"))
    return _item(call)


def _absent(target: Path, field: str) -> None:
    if os.path.lexists(target):
        raise ApiProblem(
            409,
            "hub.file_exists",
            f"{field} already exists",
            errors=[{"field": field, "code": "exists", "message": "exists"}],
        )


def project_of(call):
    """The Project row behind ``call.project`` (already authorized)."""
    project = find_accessible_project(user_of(call), call.project.id)
    if project is None:  # access withdrawn between checks
        raise not_found()
    return project


def _grades_gate(call, *targets: Path) -> None:
    """A key without full rights changes no grade (:mod:`._full_rights`)."""
    _full_rights.grades_gate(
        call, project_of(call), *(_relative(call, target) for target in targets)
    )


def serialize(call, target: Path) -> dict:
    relative = _relative(call, target)
    stat = target.stat()
    is_dir = target.is_dir()
    return {
        "id": file_id(relative),
        "path": relative,
        "kind": "directory" if is_dir else "file",
        "size_bytes": None if is_dir else stat.st_size,
        # Which AI may receive it (project_app.services.grades).
        "grade": grades.grade_of(_root(call), relative, folder=is_dir),
        "updated_at": rfc3339(datetime.fromtimestamp(stat.st_mtime, timezone.utc)),
    }


def _tree_size(target: Path) -> int:
    if not target.is_dir():
        return target.stat().st_size
    return sum(
        (Path(base) / name).stat().st_size
        for base, _dirs, names in os.walk(target)
        for name in names
    )


# --------------------------------------------------------------------------
# handlers
# --------------------------------------------------------------------------


def _entries(call, directory: Path, recursive: bool):
    try:
        children = list(os.scandir(directory))
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return
    for entry in children:
        if not is_listed_name(entry.name):
            continue
        # The same barrier as an addressed path: a symlink out of the
        # project, or into VCS metadata, is not listed.
        relative = Path(entry.path).relative_to(_root(call)).as_posix()
        if resolve_repository_path(_root(call), relative) is None:
            continue
        yield Path(entry.path)
        if recursive and entry.is_dir(follow_symlinks=False):
            yield from _entries(call, Path(entry.path), recursive)


def list_files(call) -> ApiPage:
    prefix = call.params.get("prefix")
    place = resolve(call, prefix, param="prefix") if prefix else _root(call)
    if place.is_dir():
        paths = sorted(
            _entries(call, place, bool(call.params.get("recursive"))),
            key=lambda p: p.relative_to(_root(call)).as_posix(),
        )
    elif place.is_file():
        # As ``ls`` does. A 404 made the AI say that a file in the tree does not
        # exist, when it looked for the file to delete (dev, 2026-12-23).
        paths = [place]
    else:
        raise not_found()
    page = paths[call.offset : call.offset + call.limit]
    rows = []
    for path in page:
        row = serialize(call, path.resolve())
        # The listed name, not the resolved target of an in-project link.
        relative = path.relative_to(_root(call)).as_posix()
        rows.append({**row, "id": file_id(relative), "path": relative})
    return ApiPage(
        rows, has_more=call.offset + len(page) < len(paths), total=len(paths)
    )


def _text(call, project, target: Path, grade: str) -> dict:
    """``content``, or ``content_note`` that says why there is none.

    Material of the highest grade is not put into an answer an AI reads; a
    file with a scan finding goes to the members of the project only.
    """
    if not may_give(user_of(call), project, target):
        return {"content_note": str(KEPT_MESSAGE)}
    if grade == grades.highest() != grades.lowest():
        return {
            "content_note": f"This file is graded '{grade}', so its text is not "
            "put into an answer."
        }
    return text_of(target, MAX_TEXT_BYTES, "Fetch download_url for the whole file.")


def get_file(call) -> dict:
    target = _item(call)
    data = serialize(call, target)
    facts = dict.fromkeys(
        ("content", "content_note", "download_url", "download_expires_at")
    )
    if target.is_file():
        project = project_of(call)
        facts.update(_text(call, project, target, data["grade"]))
        token, expires_at = _transfer.download_token(
            project, data["path"], user_of(call)
        )
        facts["download_url"] = full_address(f"/signed/files/{token}")
        facts["download_expires_at"] = expires_at
    return {**data, **facts}


def create_file(call) -> dict:
    target = resolve_change(call, call.params["path"], param="path")
    _absent(target, "path")
    _grades_gate(call, target)
    kind = call.params.get("kind") or "file"
    content = (call.params.get("content") or "").encode("utf-8")
    if kind == "directory":
        if content:
            raise ApiProblem(
                400, "api.invalid_parameter", "a directory takes no content"
            )
        target.mkdir(parents=True)
    else:
        _transfer.storage_gate(user_of(call), [len(content)])
        _transfer.keys_gate(target, content)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(target, "xb") as out:
                out.write(content)
        except FileExistsError:
            _absent(target, "path")
            raise
    data = serialize(call, target)
    return {**data, "created_at": data["updated_at"]}


def write_atomically(target: Path, content: bytes) -> None:
    """Replace ``target`` with ``content`` via a temp file and a rename."""
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".write-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(content)
        os.replace(temp, target)
    except BaseException:
        os.unlink(temp)
        raise


def update_file(call) -> dict:
    target = _source(call)
    if target.is_dir():
        raise ApiProblem(422, "hub.not_a_file", "a directory has no content")
    _grades_gate(call, target)
    content = call.params["content"].encode("utf-8")
    _transfer.storage_gate(user_of(call), [len(content)])
    _transfer.keys_gate(target, content)
    write_atomically(target, content)
    return serialize(call, target)


def delete_file(call) -> None:
    target = _source(call)
    _grades_gate(call, target)
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return None


def _to(call, source: Path) -> Path:
    target = resolve_change(call, call.params["to_path"], param="to_path")
    _absent(target, "to_path")
    if target.is_relative_to(source):
        raise ApiProblem(
            400,
            "hub.invalid_path",
            "to_path is inside the path being moved or copied",
            errors=[{"field": "to_path", "code": "invalid", "message": "inside"}],
        )
    _grades_gate(call, source, target)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def move_file(call) -> dict:
    source = _source(call)
    target = _to(call, source)
    try:
        move_new(_root(call), source, target)
    except FileExistsError:
        _absent(target, "to_path")
        raise
    return serialize(call, target)


def copy_file(call) -> dict:
    source = _source(call)
    _transfer.storage_gate(user_of(call), [_tree_size(source)])
    target = _to(call, source)
    try:
        if source.is_dir():
            shutil.copytree(source, target, symlinks=True)
        else:
            copy_new(_root(call), source, target)
    except FileExistsError:
        _absent(target, "to_path")
        raise
    return serialize(call, target)


def grade_file(call) -> dict:
    """Write the path's grade into ``.scitex/grades.yaml`` (``project_app.services.grades``)."""
    target = _item(call)
    _grades_gate(call, target)
    try:
        grades.set_grade(_root(call), _relative(call, target), call.params["grade"])
    except grades.GradesFileError as exc:
        raise ApiProblem(409, "hub.grades_file_invalid", str(exc)) from exc
    return serialize(call, target)

