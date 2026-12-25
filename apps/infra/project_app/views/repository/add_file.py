#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Add-file pages behind the project "Add file" menu: new-file/ and upload/."""

from __future__ import annotations

import logging
from urllib.parse import quote

from django.contrib.auth.models import User
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _

from ...models import Project
from ...services import guest_writing, keys_in_changes, placing_files
from .api.file_ops_utils import get_project_path, validate_change_path
from .api.permissions import check_project_write_access
from apps.infra.spend_app.decorators import storage_write

logger = logging.getLogger(__name__)


def _writable_project(request, username, slug):
    """Return (project, project_path, error_response)."""
    owner = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=owner)
    if not check_project_write_access(request, project):
        return None, None, HttpResponseForbidden("You cannot edit this project.")
    project_path = get_project_path(project)
    if not project_path or not project_path.exists():
        return None, None, HttpResponseForbidden("Project directory not found.")
    return project, project_path, None


def _join(directory: str, name: str) -> str:
    directory = directory.strip().strip("/")
    name = name.strip().lstrip("/")
    return f"{directory}/{name}" if directory else name


def project_new_file(request, username, slug):
    """Create a file from a name + content form, then open it."""
    project, project_path, error = _writable_project(request, username, slug)
    if error:
        return error

    context = {
        "project": project,
        "directory": request.GET.get("path", ""),
        "file_name": "",
        "file_content": "",
        "error": "",
    }
    if request.method != "POST":
        return render(request, "project_app/repository/new_file.html", context)

    directory = request.POST.get("directory", "")
    name = request.POST.get("file_name", "")
    content = request.POST.get("content", "")
    context.update(directory=directory, file_name=name, file_content=content)
    rel_path = _join(directory, name)
    full_path = validate_change_path(project_path, rel_path) if name.strip() else None

    if guest_writing.refuses(request.user, project_path, rel_path):
        context["error"] = guest_writing.REFUSED
    elif full_path is None or full_path == project_path.resolve():
        context["error"] = "Enter a valid file name inside this project."
    elif full_path.exists():
        context["error"] = f"'{rel_path}' already exists."
    else:
        try:
            keys_in_changes.check_save(full_path, content)
        except keys_in_changes.KeysInChange as stopped:
            context["error"] = stopped.words()
    if context["error"]:
        return render(
            request, "project_app/repository/new_file.html", context, status=400
        )

    full_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(full_path, "x", encoding="utf-8") as new:
            new.write(content)
    except FileExistsError:
        context["error"] = f"'{rel_path}' already exists."
        return render(
            request, "project_app/repository/new_file.html", context, status=400
        )
    return redirect(
        "project_app:file_view",
        username=username,
        slug=slug,
        file_path=rel_path,
    )


@storage_write
def project_upload_files(request, username, slug):
    """Upload one or more files into a project directory."""
    project, project_path, error = _writable_project(request, username, slug)
    if error:
        return error

    context = {
        "project": project,
        "directory": request.GET.get("path", ""),
        "error": "",
    }
    if request.method != "POST":
        return render(request, "project_app/repository/upload_files.html", context)

    directory = request.POST.get("directory", "")
    uploads = request.FILES.getlist("files")
    context["directory"] = directory
    status = 400
    if not uploads:
        context["error"] = _("Choose at least one file to upload.")
    elif guest_writing.refuses(
        request.user, project_path, *(_join(directory, one.name) for one in uploads)
    ):
        context["error"] = guest_writing.REFUSED
        status = 403
    else:
        try:
            placing_files.place(
                project_path,
                [(_join(directory, one.name), one.chunks()) for one in uploads],
                placing_files.on_conflict_of(request.POST.get("on_conflict")),
            )
        except placing_files.NamesTaken as taken:
            context["error"] = taken.words()
            context["ask"] = not taken.folders
            status = 409
        except placing_files.InvalidPlace as invalid:
            context["error"] = _("“%(name)s” is not a valid file name.") % {
                "name": invalid
            }
        except placing_files.NotAllowed as refused:
            context["error"] = refused.words()
            status = 403
        except placing_files.UnknownChoice as unknown:
            context["error"] = str(unknown)
        except keys_in_changes.KeysInChange as stopped:
            context["error"] = stopped.words()
    if context["error"]:
        return render(
            request, "project_app/repository/upload_files.html", context, status=status
        )
    logger.info("Uploaded %d file(s) to %s/%s", len(uploads), username, slug)

    clean_dir = directory.strip().strip("/")
    if clean_dir:
        project_url = reverse(
            "project_app:detail", kwargs={"username": username, "slug": slug}
        )
        redirect_url = f"{project_url}{quote(clean_dir, safe='/')}/"
        if url_has_allowed_host_and_scheme(
            redirect_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(redirect_url)
        return redirect("project_app:detail", username=username, slug=slug)
    return redirect("project_app:detail", username=username, slug=slug)


# EOF
