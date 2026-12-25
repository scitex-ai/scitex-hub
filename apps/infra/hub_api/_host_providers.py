"""The Hub's providers for two scitex-sdk host capabilities a leaf API calls.

* ``SCITEX_DOWNLOAD_LINKS`` → :class:`DownloadLinks`, behind
  ``scitex_sdk.host.download_link``: a leaf operation that hands out file
  bytes (Live Paper's ``papers.download``) answers JSON with a signed
  ``download_url`` from here, so every operation stays JSON (and an MCP tool)
  and the bytes stream outside the API worker (decision §6 "Files"). One file
  is the same ``/signed/files/<token>`` route ``hub.files.get`` uses; several
  files are one zip at ``/signed/archives/<token>`` (see ``_transfer``).
* ``SCITEX_STORAGE_GATE`` → :class:`StorageGate`, behind
  ``scitex_sdk.host.require_storage_write``: a leaf that writes project
  storage asks the same spend standing and quota check as an upload.

The SDK has already authorized the project (``project_access``) and checked
every path (inside the project, no link, a regular file) before a provider
is called; the signed routes re-check access and paths when used.
"""

from __future__ import annotations

from scitex_sdk.host import AccessError, DownloadLink, StorageBudget

from apps.infra.project_app.services.project_scope import accessible_projects

from . import _transfer
from ._common import full_address


def _project(project_id: str, user):
    owner, _, slug = str(project_id).partition("/")
    project = (
        accessible_projects(user).filter(owner__username=owner, slug=slug).first()
        if owner and slug
        else None
    )
    if project is None:
        raise AccessError("Project not available", 404)
    return project


def _user(request):
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        raise AccessError("Authentication required", 401)
    return user


def _address(path: str) -> str:
    """The link in the form ``scitex_sdk.host.DownloadLink`` takes.

    That is an ``https://`` address or a path on the host: a site without
    https (a local development server) hands out the path.
    """
    address = full_address(path)
    return address if address.startswith("https://") else path


class DownloadLinks:
    """Signed, 15-minute download links for files of an authorized project."""

    def download_link(self, project_id, paths, request, *, filename=None):
        user = _user(request)
        project = _project(project_id, user)
        if isinstance(paths, str):
            token, expires_at = _transfer.download_token(project, paths, user)
            return DownloadLink(_address(f"/signed/files/{token}"), expires_at)
        token, expires_at = _transfer.archive_token(
            project, list(paths), user, filename
        )
        return DownloadLink(_address(f"/signed/archives/{token}"), expires_at)


class StorageGate:
    """The upload path's spend-standing and quota check, for leaf writes."""

    def budget(self, project_id, request):
        # Only what the gate reports; the rest stays "not reported".
        return StorageBudget()

    def require_storage_write(self, project_id, request, *, incoming_sizes):
        _transfer.storage_gate(_user(request), incoming_sizes)


__all__ = ["DownloadLinks", "StorageGate"]
