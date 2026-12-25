"""``hub/uploads``: bytes too large for JSON, over a signed PUT (rows #16, #27, #76).

* ``POST /api/v1/hub/uploads``             reserve an upload (201 + Location):
  ``{id, path, size_bytes, upload_url, expires_at, state: "pending",
  replaced: null}``
* ``GET  /api/v1/hub/uploads/{upload_id}`` ``state`` is ``pending`` or
  ``completed``; then ``path`` is the path the file got, and ``replaced``
  says whether it replaced another file

The client then sends the bytes with ``PUT <upload_url>`` (no credential:
the URL is one, valid 1 hour, single use). The PUT accepts at most
``size_bytes``, writes atomically inside the project and answers 201; the
file is then visible through ``hub/files``. A directory at ``path`` is a 409.

``on_conflict`` says what happens to an existing file at ``path``: ``replace``
(the default) replaces it, ``refuse`` answers 409 when the upload is reserved,
or when the bytes arrive if the name was taken meanwhile, and ``keep_both``
saves the new file as ``name (2).ext``. The answer to the PUT, too, has the
final ``path`` and ``replaced``.

``size_bytes`` is capped at 5 GiB (:data:`_transfer.MAX_UPLOAD_BYTES`), and
the Hub's storage gate (spend standing, per-file and total quota: the same
check the legacy upload runs) is applied when the upload is reserved and
again when the bytes arrive.

``upload_id`` is the signed token itself; an invalid or expired one is a 404.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.project_app.services import placing_files

from . import _full_rights, _transfer
from ._common import not_found, user_of
from ._files import project_of, resolve_change

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "uploads",
        "create",
        f"{_H}:create_upload",
        summary=(
            "Send one file of up to size_bytes in two steps: this call answers an "
            "upload_url, then PUT the file's bytes to it (no key needed there)"
        ),
        params=(
            ApiField("path", "string", True, "Project-relative target path"),
            ApiField(
                "size_bytes", "integer", True, "Exact or maximum size, at most 5 GiB"
            ),
            ApiField(
                "on_conflict",
                "string",
                False,
                "When a file exists at path: replace it (default), refuse with "
                "409, or keep_both (the new one is saved as 'name (2).ext')",
                enum=(
                    placing_files.REPLACE,
                    placing_files.REFUSE,
                    placing_files.KEEP_BOTH,
                ),
            ),
        ),
        project_scoped=True,
        errors=(
            ApiError("hub.invalid_path", 400, "The path is not inside the project"),
            ApiError("hub.invalid_size", 400, "size_bytes is out of range"),
            _full_rights.ERROR,
            ApiError("hub.file_exists", 409, "A directory exists at that path, or a file with on_conflict=refuse"),
        ),
    ),
    ApiOperation(
        "hub",
        "uploads",
        "get",
        f"{_H}:get_upload",
        summary="Whether an upload's bytes have arrived",
        project_scoped=True,
    ),
)


def create_upload(call) -> dict:
    size = call.params["size_bytes"]
    if not 0 <= size <= _transfer.MAX_UPLOAD_BYTES:
        raise ApiProblem(
            400,
            "hub.invalid_size",
            f"size_bytes must be between 0 and {_transfer.MAX_UPLOAD_BYTES}",
            errors=[{"field": "size_bytes", "code": "range", "message": str(size)}],
        )
    target = resolve_change(call, call.params["path"], param="path")
    if target.is_dir():
        raise ApiProblem(409, "hub.file_exists", "a directory exists at path")
    on_conflict = call.params.get("on_conflict") or placing_files.REPLACE
    if on_conflict == placing_files.REFUSE and target.exists():
        raise ApiProblem(409, "hub.file_exists", "a file exists at path")
    relative = target.relative_to(call.project.root.resolve()).as_posix()
    project = project_of(call)
    _full_rights.grades_gate(call, project, relative)
    _transfer.storage_gate(user_of(call), [size])
    return _transfer.upload_token(
        project, relative, user_of(call), size, on_conflict
    )


def get_upload(call) -> dict:
    upload = _transfer.read_upload(call.id or "")
    if upload is None or upload["p"] != project_of(call).pk:
        raise not_found()
    return {
        "id": call.id,
        "path": upload["f"],
        "size_bytes": upload["n"],
        "state": upload["state"],
        "replaced": upload["replaced"],
        "expires_at": upload["e"],
    }
