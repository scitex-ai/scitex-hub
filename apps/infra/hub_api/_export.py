"""``hub/projects`` export: a project's files as one zip, for a program with a key.

* ``POST /api/v1/hub/projects/{project_id}/export``  (read-only action,
  scope ``hub:projects:read``, no ``Idempotency-Key``) answers
  ``{project_id, format: "zip", download_url, expires_at, size_bytes: null}``;
* ``GET  /signed/exports/<token>``  streams the zip, outside /api/ like the
  other signed byte routes (``_transfer``).

Anyone who can view the project (``_projects.find``) may export it. The token
is a :class:`django.core.signing.TimestampSigner` signature over (project pk,
user pk) with its own salt, valid :data:`EXPORT_TTL_SECONDS` (15 minutes).
The URL is the credential: no cookie or bearer is read. On use it re-checks
that the user is still active and can still view the project, and that the
project still has local files within the size limit.

The archive holds what the file listing shows (see
``project_app.services.project_archive``). ``size_bytes`` is null because the
compressed size is known only once the stream ends. An export larger than the
smaller of ``MAX_EXPORT_BYTES`` and the caller's storage quota is refused with
413 ``hub.export_too_large``. A remote project (no files on the Hub) is a 404.
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.core import signing
from django.views.decorators.http import require_http_methods
from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError

from apps.infra.project_app.models import Project
from apps.infra.project_app.services import project_archive

from ._common import full_address, not_found, user_of
from ._projects import find
from ._transfer import _expires, _not_found, _problem

_H = __name__

EXPORT_TTL_SECONDS = 15 * 60
_EXPORT_SALT = "hub.projects.export"
_TOO_LARGE = ApiError(
    "hub.export_too_large", 413, "The project is larger than an export may be"
)

OPERATIONS = (
    ApiOperation(
        "hub",
        "projects",
        "export",
        f"{_H}:export_project",
        item=True,
        read_only=True,
        summary="A 15-minute signed download_url for the project's files as a zip",
        errors=(_TOO_LARGE,),
    ),
)


def _signer() -> signing.TimestampSigner:
    return signing.TimestampSigner(salt=_EXPORT_SALT)


def _checked_files(project, user):
    """``(files, left_out)`` to export, or ``None`` (no local files); 413 past
    the limit."""
    root = project_archive.project_root(project)
    if root is None:
        return None
    files, left_out = project_archive.for_user(
        project, project_archive.members(root), user
    )
    limit = project_archive.limit_bytes(user)
    if project_archive.total_bytes(files) > limit:
        raise ApiProblem(
            413,
            "hub.export_too_large",
            f"this project is larger than the {limit} bytes an export may hold",
        )
    return files, left_out


def export_project(call) -> dict:
    user = user_of(call)
    project = find(call.id, user)
    if _checked_files(project, user) is None:
        raise not_found()
    token = _signer().sign_object({"p": project.pk, "u": user.pk})
    return {
        "project_id": call.id,
        "format": "zip",
        "download_url": full_address(f"/signed/exports/{token}"),
        "expires_at": _expires(EXPORT_TTL_SECONDS),
        "size_bytes": None,
    }


@require_http_methods(["GET"])
def export_view(request, token: str):
    """Stream the zip an export token names, if the grant still holds."""
    try:
        payload = _signer().unsign_object(token, max_age=EXPORT_TTL_SECONDS)
    except (signing.BadSignature, ValueError, TypeError):
        return _not_found()
    if not isinstance(payload, dict):
        return _not_found()
    user = User.objects.filter(pk=payload.get("u"), is_active=True).first()
    project = Project.objects.select_related("owner").filter(pk=payload.get("p"))
    project = project.first() if user is not None else None
    if project is None or not project.can_view(user):
        return _not_found()
    try:
        checked = _checked_files(project, user)
    except ApiProblem as exc:
        return _problem(exc.status, exc.code, exc.detail)
    if checked is None:
        return _not_found()
    return project_archive.response(project, *checked)


__all__ = ["EXPORT_TTL_SECONDS", "OPERATIONS", "export_project", "export_view"]
