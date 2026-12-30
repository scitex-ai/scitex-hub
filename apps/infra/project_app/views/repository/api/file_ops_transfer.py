#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""File Operations API - Transfer Operations (move, upload, upload_url)."""

from __future__ import annotations

import json
import logging
import mimetypes
import os

import requests
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from ....services import placing_files
from ....services.failed_answer import (
    INCOMPLETE_REQUEST,
    NO_FILE_CHOSEN,
    failed_json,
)
from .file_ops_utils import (
    err_exists,
    err_invalid_path,
    err_json,
    err_not_found,
    get_project_context,
    git_auto_commit,
    stopped_guest,
    validate_change_path,
)
from apps.infra.spend_app.decorators import storage_write
from apps.infra.spend_app.services import gate

logger = logging.getLogger(__name__)

# Cap on URL downloads (tenant-supplied source) to bound disk usage / abuse.
_MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024  # 100 MiB


@require_http_methods(["POST"])
def api_file_move(request, username, slug):
    """Move a file or directory. For symlinks: recalculates relative path."""
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        source_path = data.get("source_path", "").strip()
        dest_path = data.get("dest_path", "").strip()

        if not source_path or not dest_path:
            return JsonResponse(
                {"success": False, "error": INCOMPLETE_REQUEST},
                status=400,
            )

        if stopped := stopped_guest(request, project_path, source_path, dest_path):
            return stopped

        source_full = validate_change_path(project_path, source_path)
        dest_full = validate_change_path(project_path, dest_path)

        if not source_full or not dest_full:
            return err_invalid_path()

        if not source_full.exists() and not source_full.is_symlink():
            return err_not_found()

        if dest_full.exists():
            return err_exists()

        if str(dest_full).startswith(str(source_full) + "/"):
            return JsonResponse(
                {"success": False, "error": _("A folder cannot be moved into itself.")},
                status=400,
            )

        if source_full.is_symlink():
            _move_symlink(source_full, dest_full, source_path, dest_path)
        else:
            dest_full.parent.mkdir(parents=True, exist_ok=True)
            placing_files.move_new(project_path, source_full, dest_full)

        git_auto_commit(project, project_path, dest_path, "Moved")
        return JsonResponse(
            {
                "success": True,
                "message": "Moved successfully",
                "source_path": source_path,
                "dest_path": dest_path,
            }
        )

    except json.JSONDecodeError:
        return err_json()
    except FileExistsError:
        return err_exists()
    except Exception as e:
        logger.error(f"Error moving file: {e}", exc_info=True)
        return failed_json()


def _move_symlink(source_full, dest_full, source_path, dest_path):
    """Move symlink by recalculating relative path."""
    link_target = source_full.resolve()
    dest_full.parent.mkdir(parents=True, exist_ok=True)
    new_relative = os.path.relpath(link_target, dest_full.parent)
    dest_full.symlink_to(new_relative)
    source_full.unlink()
    logger.info(f"Moved symlink: {source_path} -> {dest_path} (target: {new_relative})")


def _wrong(message: str) -> JsonResponse:
    return JsonResponse({"success": False, "error": message}, status=400)


def _saved(message: str, placed: list[placing_files.Placed]) -> JsonResponse:
    """``path`` and ``size`` are those of the first file; ``files`` has all."""
    return JsonResponse(
        {
            "success": True,
            "message": message,
            "path": placed[0].path,
            "size": placed[0].size,
            "files": [
                {
                    "requested_path": one.asked,
                    "path": one.path,
                    "size": one.size,
                    "replaced": one.replaced,
                }
                for one in placed
            ],
        }
    )


def _upload_paths(paths: list[str], names: list[str]) -> list[str] | None:
    """Where each file goes; ``None`` when the paths do not fit the files.

    One path per file, or one folder (it ends with "/") for all of them, or
    none: then each file goes to the project's root under its own name.
    """
    paths = [path.strip() for path in paths]
    if not any(paths):
        return names
    if len(paths) == 1 and paths[0].endswith("/"):
        paths *= len(names)
    if len(paths) != len(names) or not all(paths):
        return None
    return [
        path + name if path.endswith("/") else path for path, name in zip(paths, names)
    ]


@require_http_methods(["POST"])
@storage_write
def api_file_upload(request, username, slug):
    """Upload one or more files to the project: all of them, or none.

    Form fields: ``file`` (repeatable), ``path`` (one per file, or one folder
    ending with "/"), ``on_conflict`` (``refuse``, ``replace``, ``keep_both``).
    With ``check_only=1`` and only ``path`` fields nothing is saved; the
    answer says whether the names are free.
    """
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error
        on_conflict = placing_files.on_conflict_of(request.POST.get("on_conflict"))

        paths = request.POST.getlist("path")
        if request.POST.get("check_only") in ("1", "true"):
            if stopped := stopped_guest(request, project_path, *paths):
                return stopped
            placing_files.check_names(project_path, [path.strip() for path in paths])
            return JsonResponse({"success": True, "conflicts": [], "folders": []})

        files = request.FILES.getlist("file")
        if not files:
            return _wrong(NO_FILE_CHOSEN)
        paths = _upload_paths(paths, [file.name for file in files])
        if paths is None:
            return _wrong('Send one path per file, or one folder that ends with "/"')

        if stopped := stopped_guest(request, project_path, *paths):
            return stopped

        placed = placing_files.place(
            project_path,
            [(path, file.chunks()) for path, file in zip(paths, files)],
            on_conflict,
        )
        for one in placed:
            git_auto_commit(project, project_path, one.path, "Uploaded")
        return _saved("File uploaded successfully", placed)

    except placing_files.REFUSALS as stopped:
        return stopped.as_json()
    except Exception as e:
        logger.error(f"Error uploading file: {e}", exc_info=True)
        return failed_json()


class _TooLarge(Exception):
    """The address sends more than :data:`_MAX_DOWNLOAD_BYTES`."""


def _downloaded(resp, user):
    """The bytes of *resp*, within our limit and the user's storage quota."""
    total = 0
    for chunk in resp.iter_content(chunk_size=8192):
        total += len(chunk)
        if total > _MAX_DOWNLOAD_BYTES:
            raise _TooLarge
        yield chunk
    gate.require_storage_write(user, incoming_sizes=[total])


def _place_download(project_path, file_path, resp, user, on_conflict):
    """Save what *resp* sends. Taken names are refused before it is read."""
    return placing_files.place(
        project_path, [(file_path, _downloaded(resp, user))], on_conflict
    )


@require_http_methods(["POST"])
@storage_write
def api_file_upload_url(request, username, slug):
    """Download a file from URL and save to project.

    JSON fields: ``url``, ``path``, ``on_conflict`` (as in ``api_file_upload``).
    """
    resp = None
    try:
        project, project_path, error = get_project_context(request, username, slug)
        if error:
            return error

        data = json.loads(request.body)
        url = data.get("url", "").strip()
        file_path = data.get("path", "").strip()
        on_conflict = placing_files.on_conflict_of(data.get("on_conflict"))

        if not url:
            return _wrong(_("Enter the address of a file."))

        # SSRF protection: a bare requests.get on a tenant-supplied URL can reach
        # internal services (127.0.0.1 Gitea, 169.254.169.254 cloud metadata,
        # RFC1918 mgmt/DB). fetch_public_url resolves the host ONCE, rejects any
        # non-public address, and PINS the vetted IP for the socket so a
        # DNS-rebinding second lookup cannot retarget the connection; every
        # redirect hop is pinned the same way and non-http(s) schemes are
        # rejected. See apps/infra/project_app/url_safety.py.
        from apps.infra.project_app.url_safety import fetch_public_url

        try:
            resp = fetch_public_url(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; SciTeX/1.0)"},
            )
            resp.raise_for_status()
        except ValueError:
            logger.warning("An address to download was refused", exc_info=True)
            return _wrong(
                _("This address cannot be used. Give a public http or https address.")
            )
        except requests.RequestException:
            logger.warning("A download failed", exc_info=True)
            return _wrong(_("The file could not be downloaded from this address."))

        if not file_path or file_path.endswith("/"):
            file_path += _determine_filename(url, resp)
        if stopped := stopped_guest(request, project_path, file_path):
            return stopped
        placed = _place_download(
            project_path, file_path, resp, request.user, on_conflict
        )
        git_auto_commit(project, project_path, placed[0].path, "Downloaded")
        return _saved("File downloaded successfully", placed)

    except json.JSONDecodeError:
        return err_json()
    except placing_files.REFUSALS as stopped:
        return stopped.as_json()
    except _TooLarge:
        return _wrong(
            _("The file is larger than %(limit)s MB, the most that can be downloaded.")
            % {"limit": _MAX_DOWNLOAD_BYTES // (1024 * 1024)}
        )
    except gate.Refused as refused:
        return gate.refusal_json(refused)
    except Exception as e:
        logger.error(f"Error downloading file from URL: {e}", exc_info=True)
        return failed_json()
    finally:
        if resp is not None:
            resp.close()


def _determine_filename(url, resp):
    """Determine filename from URL or response headers."""
    cd = resp.headers.get("Content-Disposition", "")
    if "filename=" in cd:
        return cd.split("filename=")[-1].strip("\"'")

    file_path = url.split("/")[-1].split("?")[0] or "download"
    if "." not in file_path:
        content_type = resp.headers.get("Content-Type", "").split(";")[0]
        ext = mimetypes.guess_extension(content_type) or ".bin"
        file_path += ext

    return file_path


# EOF
