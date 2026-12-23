"""Signed byte transfer for ``hub/files`` and ``hub/uploads`` (decision §6 "Files").

Every ``hub`` operation stays JSON (so it is also an MCP tool); file bytes
travel over two short-lived signed URLs OUTSIDE /api/:

* ``GET /signed/files/<token>``   download one file (``files.get`` →
  ``download_url``), valid :data:`DOWNLOAD_TTL_SECONDS` (15 minutes);
* ``PUT /signed/uploads/<token>`` write one file (``uploads.create`` →
  ``upload_url``), valid :data:`UPLOAD_TTL_SECONDS` (1 hour), single use,
  at most the declared ``size_bytes``.

A token is a :class:`django.core.signing.TimestampSigner` signature over
(project pk, project-relative path, user pk), salted per purpose so a
download token cannot be replayed as an upload. The URL is the credential:
no cookie or bearer is read. Holding a valid token is not enough on its own;
each request re-checks that the user can still reach (download) or edit
(upload) the project and that the path still resolves inside it.

Tokens use only ``[A-Za-z0-9._:-]``, so an upload token is also the
``upload_id`` path segment (API-F004).
"""

from __future__ import annotations

import os
import re
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from django.contrib.auth.models import User
from django.core import signing
from django.core.cache import cache
from django.http import JsonResponse, StreamingHttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from scitex_sdk.app.api_exec import ApiProblem, problem_from
from scitex_sdk.host import StorageRefused

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.file_findings import may_give
from apps.infra.project_app.services.filesystem.paths import get_project_root_path
from apps.infra.project_app.services.filesystem.permissions import (
    resolve_repository_path,
)
from apps.infra.project_app.services.project_scope import accessible_projects
from apps.infra.spend_app.services import gate
from apps.user_content import user_file_response

from ._common import rfc3339

DOWNLOAD_TTL_SECONDS = 15 * 60
UPLOAD_TTL_SECONDS = 60 * 60
#: Hard ceiling of one upload, before the account's own per-file quota
#: (``SCITEX_HUB_QUOTA_STORAGE_FILE_UPLOAD_MB``) is applied by the gate.
MAX_UPLOAD_BYTES = 5 * 1024**3
_CHUNK = 1024 * 1024

_DOWNLOAD_SALT = "hub.files.download"
_ARCHIVE_SALT = "hub.files.archive"
#: An archive filename: a plain ``*.zip`` name (``scitex_sdk.host.download_link``).
_ARCHIVE_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,200}\.zip$")
_UPLOAD_SALT = "hub.uploads.put"
_STATE_KEY = "hub.uploads.state:{}"


def _signer(salt: str) -> signing.TimestampSigner:
    return signing.TimestampSigner(salt=salt)


def _expires(ttl: int) -> str:
    return rfc3339(datetime.fromtimestamp(int(time.time()) + ttl, tz=timezone.utc))


def storage_gate(user, sizes) -> None:
    """The Hub's storage gate (spend standing + quota), as the legacy upload.

    The same check ``spend_app.decorators.storage_write`` runs; a refusal
    becomes the SDK's storage problem (``host.<code>`` with ``link``).
    """
    try:
        gate.require_storage_write(user, incoming_sizes=[int(s) for s in sizes])
    except gate.Refused as exc:
        raise StorageRefused(
            exc.message, exc.http_status, code=exc.code, link=exc.link or None
        ) from None


def keys_gate(target: Path, content) -> None:
    """Refuse a write that brings a key into a public project."""
    from apps.infra.project_app.services import keys_in_changes

    try:
        keys_in_changes.check_save(target, content)
    except keys_in_changes.KeysInChange as stopped:
        raise ApiProblem(422, "hub.keys_in_change", stopped.words()) from None


# --------------------------------------------------------------------------
# tokens
# --------------------------------------------------------------------------


def download_token(project: Project, path: str, user) -> tuple[str, str]:
    """``(token, expires_at)`` for downloading ``path`` of ``project``."""
    token = _signer(_DOWNLOAD_SALT).sign_object(
        {"p": project.pk, "f": path, "u": user.pk}
    )
    return token, _expires(DOWNLOAD_TTL_SECONDS)


def archive_token(
    project: Project, paths: list[str], user, filename: str
) -> tuple[str, str]:
    """``(token, expires_at)`` for one zip of ``paths`` of ``project``."""
    token = _signer(_ARCHIVE_SALT).sign_object(
        {"p": project.pk, "f": list(paths), "u": user.pk, "n": filename}
    )
    return token, _expires(DOWNLOAD_TTL_SECONDS)


def upload_token(project: Project, path: str, user, size_bytes: int) -> dict:
    """A new pending upload: ``{id, path, upload_url, expires_at, state}``."""
    expires_at = _expires(UPLOAD_TTL_SECONDS)
    token = _signer(_UPLOAD_SALT).sign_object(
        {
            "p": project.pk,
            "f": path,
            "u": user.pk,
            "n": int(size_bytes),
            "e": expires_at,
            "k": uuid.uuid4().hex,
        }
    )
    return {
        "id": token,
        "path": path,
        "size_bytes": int(size_bytes),
        "upload_url": f"/signed/uploads/{token}",
        "expires_at": expires_at,
        "state": "pending",
        "created_at": _expires(0),
    }


def _unsign(token: str, salt: str, ttl: int) -> dict | None:
    try:
        payload = _signer(salt).unsign_object(token, max_age=ttl)
    except (signing.BadSignature, ValueError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None


def read_upload(token: str) -> dict | None:
    """The upload a token names, with its state, or ``None`` (invalid/expired)."""
    payload = _unsign(token, _UPLOAD_SALT, UPLOAD_TTL_SECONDS)
    if payload is None:
        return None
    state = cache.get(_STATE_KEY.format(payload["k"])) or "pending"
    return {**payload, "state": state}


# --------------------------------------------------------------------------
# byte routes
# --------------------------------------------------------------------------


def _problem(status: int, code: str, detail: str, **extra) -> JsonResponse:
    request_id = uuid.uuid4().hex
    problem = ApiProblem(status, code, detail, extra=extra or None)
    response = JsonResponse(
        problem.body(request_id), status=status, content_type="application/problem+json"
    )
    response["X-Request-Id"] = request_id
    return response


def _not_found() -> JsonResponse:
    return _problem(404, "api.not_found", "not found")


def _target(payload: dict, *, write: bool):
    """``(user, project, path)`` when the grant still holds, else ``None``."""
    user = User.objects.filter(pk=payload.get("u"), is_active=True).first()
    if user is None:
        return None
    project = accessible_projects(user).filter(pk=payload.get("p")).first()
    if project is None or (write and not project.can_edit(user)):
        return None
    root = get_project_root_path(project.owner, project)
    if root is None:
        return None
    target = resolve_repository_path(root, str(payload.get("f", "")))
    if target is None or target == root.resolve():
        return None
    if not write and not may_give(user, project, target):
        return None
    return user, project, target


@require_http_methods(["GET", "HEAD"])
def download_view(request, token: str):
    """Serve one project file named by a download token."""
    payload = _unsign(token, _DOWNLOAD_SALT, DOWNLOAD_TTL_SECONDS)
    found = _target(payload, write=False) if payload else None
    if found is None or not found[2].is_file():
        return _not_found()
    target = found[2]
    return user_file_response(target.open("rb"), target.name, download=True)


@require_http_methods(["GET"])
def archive_view(request, token: str):
    """Stream one zip of the project files an archive token names.

    Every file is re-checked as a single download is (the user can still
    reach the project; the path still resolves inside it to a regular file
    without crossing VCS metadata). Past the user's export limit: 413.
    """
    from apps.infra.project_app.services import project_archive
    from django.utils.http import content_disposition_header

    from apps.user_content import harden_user_file_headers

    payload = _unsign(token, _ARCHIVE_SALT, DOWNLOAD_TTL_SECONDS)
    paths = payload.get("f") if payload else None
    name = payload.get("n") if payload else None
    if not isinstance(paths, list) or not paths or not isinstance(name, str):
        return _not_found()
    if not _ARCHIVE_NAME.match(name):
        return _not_found()
    files = []
    user = None
    for path in paths:
        found = _target({**payload, "f": path}, write=False)
        if found is None or not found[2].is_file() or not isinstance(path, str):
            return _not_found()
        user = found[0]
        files.append((found[2], path))
    limit = project_archive.limit_bytes(user)
    if project_archive.total_bytes(files) > limit:
        return _problem(
            413,
            "hub.export_too_large",
            f"this archive is larger than the {limit} bytes an export may hold",
        )
    reply = StreamingHttpResponse(
        project_archive.stream(files), content_type="application/zip"
    )
    reply.headers["Content-Disposition"] = content_disposition_header(True, name)
    return harden_user_file_headers(reply)


@csrf_exempt
@require_http_methods(["PUT"])
def upload_view(request, token: str):
    """Write the body of a PUT to the path an upload token names (201)."""
    upload = read_upload(token)
    found = _target(upload, write=True) if upload else None
    if found is None:
        return _not_found()
    user, _project, target = found
    limit = int(upload["n"])
    if upload["state"] == "completed":
        return _problem(409, "hub.upload_completed", "this upload is already done")
    try:
        declared = int(request.META.get("CONTENT_LENGTH") or "")
    except ValueError:
        # Without a length the body cannot be bounded up front, and a chunked
        # body would otherwise be read as empty: refuse rather than guess.
        return _problem(411, "hub.length_required", "send Content-Length")
    if declared < 0 or declared > limit:
        return _too_large(limit)
    if target.is_dir():
        return _problem(409, "hub.file_exists", "a directory exists at this path")
    try:
        storage_gate(user, [declared])
    except StorageRefused as exc:
        problem = problem_from(exc)
        return _problem(problem.status, problem.code, problem.detail, **problem.extra)
    try:
        written = _write_atomically(request, target, limit)
    except ApiProblem as stopped:
        return _problem(stopped.status, stopped.code, stopped.detail)
    if written is None:
        return _too_large(limit)
    cache.set(_STATE_KEY.format(upload["k"]), "completed", UPLOAD_TTL_SECONDS)
    return JsonResponse(
        {
            "data": {
                "id": token,
                "path": upload["f"],
                "size_bytes": written,
                "state": "completed",
            }
        },
        status=201,
    )


def _too_large(limit: int) -> JsonResponse:
    return _problem(
        413, "hub.upload_too_large", f"this upload accepts at most {limit} bytes"
    )


def _write_atomically(request, target, limit: int) -> int | None:
    """Stream the body to a temp file beside ``target``, then rename.

    Returns the byte count, or ``None`` (nothing written) past ``limit``.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".upload-")
    total = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := request.read(_CHUNK):
                total += len(chunk)
                if total > limit:
                    raise OverflowError
                out.write(chunk)
        keys_gate(target, Path(temp))
        os.replace(temp, target)
    except OverflowError:
        os.unlink(temp)
        return None
    except BaseException:
        os.unlink(temp)
        raise
    return total


__all__ = [
    "DOWNLOAD_TTL_SECONDS",
    "MAX_UPLOAD_BYTES",
    "UPLOAD_TTL_SECONDS",
    "archive_token",
    "archive_view",
    "download_token",
    "download_view",
    "keys_gate",
    "read_upload",
    "storage_gate",
    "upload_token",
    "upload_view",
]
