#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/project/__init__.py
"""SciTeX Hub project management over the Hub's v1 API.

Project CRUD (Python API), one call per ``hub.projects.*`` operation
(``/api/v1/hub/projects``)::

    from scitex_hub.project import project_list, project_create

    projects = project_list()
    new = project_create("my-project", description="My research")
    project_get("me/my-project")          # owner/slug, a bare slug, or prj_<uid>
    project_update("my-project", visibility="public")
    project_delete("my-project")          # confirms with the project's handle

    # Its files (hub.files.*): file_list, file_get, file_create,
    # file_update, file_delete, file_move, file_copy (see ._files).

    # Create as an app project (the agent-programmatic publish flow).
    app = project_create("my-tool", category="app")
    # -> name becomes "my-tool_app" (auto-suffix), is_app=True.

Errors are :class:`scitex_hub._v1.HubApiError` (a ``RuntimeError``) carrying
the server's problem+json ``status``/``code``/``detail``.

Sandboxed file-operation handlers (async, used by MCP tools) live in
:mod:`scitex_hub.project._mcp.handlers`.
"""

from __future__ import annotations

from typing import Callable, Optional

from .. import _v1
from ._naming import suggest_project_name, validate_project_name


def _require_valid_name(name: str) -> None:
    """Refuse an invalid name before the server call, with the same message."""
    valid, error = validate_project_name(name)
    if not valid:
        raise ValueError(error)


#: Top-level project categories. Currently only ``"app"`` adds non-default
#: semantics (sets ``is_app=True`` server-side + auto-suffixes the name with
#: ``_app`` if missing). ``"project"`` is the default research-project shape
#: and adds no extra fields — listed here so the API surface is closed and
#: ``--category`` can be exhaustively validated CLI-side.
PROJECT_CATEGORIES: tuple[str, ...] = ("project", "app")

#: Suffix appended to app-project names when ``category="app"`` and the
#: name doesn't already end with it. Mirrors the operator-12845 directive
#: ("the project NAME likely needs an 'app' SUFFIX").
APP_NAME_SUFFIX = "_app"


def _apply_app_suffix(name: str) -> str:
    """Return ``name`` with ``_app`` appended unless already present.

    The check is suffix-only (not substring) so e.g. ``my_app_repo`` stays
    untouched and only ``my_app`` round-trips through unchanged.
    """
    if name.endswith(APP_NAME_SUFFIX):
        return name
    return f"{name}{APP_NAME_SUFFIX}"


def _caller(call_fn: Optional[Callable]) -> Callable:
    """The v1 call function (``_v1.call_data``) unless a test injects one."""
    return call_fn if call_fn is not None else _v1.call_data


def project_id(ref: str, *, call_fn: Optional[Callable] = None) -> str:
    """The v1 ``project_id`` for ``ref``.

    ``ref`` is ``owner/slug``, ``owner~slug``, ``prj_<uid>`` or a bare slug of
    one of the caller's own projects (the owner is looked up with
    ``hub.users.get me``).
    """
    ref = ref.strip().strip("/")
    if ref.startswith("prj_") or "~" in ref:
        return ref
    if "/" in ref:
        return ref.replace("/", "~", 1)
    me = _caller(call_fn)("hub.users.get", user_id="me")
    return f"{me['username']}~{ref}"


def project_list(
    *, q: Optional[str] = None, limit: Optional[int] = None, call_fn=None
) -> list[dict]:
    """Projects the caller owns or collaborates on (every page, newest first).

    Args:
        q: Optional name fragment.
        limit: Maximum number of projects (``None`` = all).
        call_fn: Test seam, ``(operation_id, **params) -> list``.
    """
    if call_fn is not None:
        return call_fn("hub.projects.list", q=q, limit=limit)
    return _v1.call_all("hub.projects.list", q=q, limit=limit)


def project_get(ref: str, *, call_fn=None) -> dict:
    """One project by ``owner/slug``, bare slug or ``prj_<uid>``."""
    call = _caller(call_fn)
    return call("hub.projects.get", project_id=project_id(ref, call_fn=call_fn))


def project_create(
    name: str,
    description: str = "",
    template: Optional[str] = None,
    *,
    visibility: str = "private",
    category: str = "project",
    app_category: str | None = None,
    call_fn=None,
) -> dict:
    """Create a new SciTeX Hub project (``hub.projects.create``).

    Args:
        name: Project name. When ``category="app"`` and the name does not
            already end with ``_app``, the suffix is appended automatically
            before the server call.
        description: Optional description.
        template: Not supported by the API: a project created here starts
            empty. Passing a template raises ``ValueError`` (choose one on the
            web page instead) rather than silently ignoring it.
        visibility: ``"private"`` (default) or ``"public"``.
        category: One of :data:`PROJECT_CATEGORIES`. ``"app"`` marks the new
            project as an app plugin (``is_app=True``) — it does NOT submit it
            to the registry; that is :mod:`scitex_hub.appmaker` ``publish``.
        app_category: Optional app sub-category; only with ``category="app"``.
        call_fn: Test seam, ``(operation_id, **params) -> dict``.

    Returns:
        The created project (``id``, ``handle``, ``uid``, ``name``,
        ``web_url``, ...).

    Raises:
        ValueError: invalid ``category``/``app_category``/name or a template.
        HubApiError: the server refused (name taken, quota, auth...).
    """
    if category not in PROJECT_CATEGORIES:
        raise ValueError(
            f"category must be one of {PROJECT_CATEGORIES!r}, got {category!r}"
        )
    if template:
        raise ValueError(
            "templates are not available through the API; the project is "
            "created empty (choose a template on the web page instead)"
        )
    is_app = category == "app"
    if is_app:
        name = _apply_app_suffix(name)
    elif app_category:
        # Non-app project with app_category is a programming error — surface
        # rather than silently dropping the field.
        raise ValueError(
            f"app_category is only valid when category='app'; got category={category!r}"
        )
    _require_valid_name(name)

    params: dict[str, object] = {
        "name": name,
        "description": description,
        "visibility": visibility,
    }
    if is_app:
        params["is_app"] = True
        if app_category:
            params["app_category"] = app_category
    return _caller(call_fn)("hub.projects.create", **params)


def project_update(
    ref: str,
    *,
    description: Optional[str] = None,
    visibility: Optional[str] = None,
    call_fn=None,
) -> dict:
    """Change a project's description and/or visibility (``hub.projects.update``)."""
    params = {
        k: v
        for k, v in (("description", description), ("visibility", visibility))
        if v is not None
    }
    if not params:
        raise ValueError("nothing to update: pass description and/or visibility")
    pid = project_id(ref, call_fn=call_fn)
    return _caller(call_fn)("hub.projects.update", project_id=pid, **params)


def project_delete(ref: str, *, call_fn=None) -> bool:
    """Delete a project (owner only), confirming with its ``owner/slug`` handle.

    Returns:
        True once the server has deleted it.
    """
    call = _caller(call_fn)
    project = project_get(ref, call_fn=call_fn)
    call("hub.projects.delete", project_id=project["id"], confirm=project["handle"])
    return True


def project_reset(ref: str, *, dry_run: bool = False, call_fn=None) -> dict:
    """Return a project to its initial state (``hub.projects.reset``).

    Files go back to the first commit as one new commit (history is kept),
    untracked app outputs are deleted and the AI pane starts a new
    conversation. Only on deployments with ``SCITEX_HUB_PROJECT_RESET_ENABLED``
    (404 elsewhere); owner or staff. ``dry_run=True`` changes nothing and
    returns what a reset would do (``confirm_text`` included).
    """
    call = _caller(call_fn)
    project = project_get(ref, call_fn=call_fn)
    if dry_run:
        return call("hub.projects.reset", project=project["handle"], dry_run=True)
    return call(
        "hub.projects.reset", project=project["handle"], confirm=project["handle"]
    )


def project_rename(slug: str, new_name: str, *, call_fn=None) -> dict:
    """Rename a project (``hub.projects.rename``), confirming with its handle.

    The URL name, the Gitea repository and the project directory move
    together (all or nothing) and the old URL redirects. Owner or staff.

    Returns:
        The renamed project (``handle``, ``web_url``, ``old_slug`` ...).

    Raises:
        ValueError: ``new_name`` is not a valid project name.
    """
    _require_valid_name(new_name)
    call = _caller(call_fn)
    project = project_get(slug, call_fn=call_fn)
    return call(
        "hub.projects.rename",
        project_id=project["id"],
        name=new_name,
        confirm=project["handle"],
    )


from ._files import (  # noqa: E402  (they look projects up with project_get)
    file_copy,
    file_create,
    file_delete,
    file_get,
    file_grade,
    file_list,
    file_move,
    file_update,
)

__all__ = [
    "APP_NAME_SUFFIX",
    "PROJECT_CATEGORIES",
    "file_copy",
    "file_create",
    "file_delete",
    "file_get",
    "file_grade",
    "file_list",
    "file_move",
    "file_update",
    "project_create",
    "project_delete",
    "project_get",
    "project_id",
    "project_list",
    "project_rename",
    "project_reset",
    "project_update",
    "suggest_project_name",
    "validate_project_name",
]

# EOF
