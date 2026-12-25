#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The "Open with" menu: which installed apps can open a project or a file.

One menu on the project and file pages replaces a button per app. Whether an
app belongs in it is decided by its own manifest ``opens`` declaration, read
through ``scitex_sdk.app.embed.normalize_opens``; the hub only decides where
the menu is shown. No app is named here.

Entries link to the app's canonical URL::

    /apps/<slug>/?project=<owner>/<slug>[&<file_param>=<project-relative path>]

The link only points at the app; the app's own project permission checks
still apply when it is followed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import quote, urlencode

from .manifest_display import manifest_display_fields, prettify_module_name
from .plugin_apps import _configs

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OpenWithEntry:
    """One menu row: what the viewer sees and where it leads."""

    label: str
    icon: str
    url: str


def menu_entries(
    configs: Iterable,
    project_id: str,
    root: Optional[Path],
    file_path: Optional[str] = None,
) -> list[OpenWithEntry]:
    """Menu rows for the plugin ``configs`` that can open this project or file.

    Without ``file_path`` an app is listed when the project at ``root`` holds
    one of its ``projects_with`` markers. With ``file_path`` (project-relative)
    an app is listed when the file has one of its ``file_extensions``.

    A malformed ``opens`` is logged and that app is left out. The SDK
    validator already rejects it at publish time, so this is the one place a
    broken leaf manifest must not take a project page down with it.
    """
    from scitex_sdk.app.embed import normalize_opens

    ranked = []
    for config in configs:
        manifest = getattr(config, "manifest", None) or {}
        slug = str(manifest.get("slug") or getattr(config, "label", ""))
        try:
            opens = normalize_opens(manifest.get("opens"))
        except ValueError as exc:
            logger.error(
                "[open_with] %s has a malformed manifest 'opens'; not offered: %s",
                slug,
                exc,
            )
            continue
        if opens is None or not slug:
            continue
        query = {"project": project_id}
        if file_path is None:
            if root is None or not opens.opens_project(root):
                continue
        else:
            if not opens.opens_file(Path(file_path).name):
                continue
            query[opens.file_param] = file_path
        display = manifest_display_fields(manifest)
        entry = OpenWithEntry(
            label=display["label"] or prettify_module_name(slug),
            icon=display["icon"],
            url=f"/apps/{quote(slug, safe='')}/?{urlencode(query, safe='/')}",
        )
        ranked.append((manifest.get("order", 90), entry.label.casefold(), entry))
    return [entry for *_, entry in sorted(ranked, key=lambda row: row[:2])]


def open_with_entries(
    project, viewer, file_path: Optional[str] = None, configs=None
) -> list[OpenWithEntry]:
    """Menu rows for ``project`` (or one of its files) as seen by ``viewer``.

    Only a project the viewer may open in an app is offered: the same
    access-scoped lookup the apps' project picker uses. Anyone else gets no
    menu. ``configs`` defaults to the installed plugin apps.
    """
    from apps.infra.project_app.services.filesystem.paths import (
        get_project_root_path,
    )
    from apps.infra.project_app.services.filesystem.permissions import (
        canonical_repository_relative_path,
    )
    from apps.infra.project_app.services.project_scope import (
        accessible_projects,
        project_key,
    )

    if not accessible_projects(viewer).filter(pk=project.pk).exists():
        return []
    relative = None
    if file_path is not None:
        canonical = canonical_repository_relative_path(file_path)
        if canonical is None:
            return []
        relative = canonical.as_posix()
    return menu_entries(
        _configs() if configs is None else configs,
        project_key(project),
        get_project_root_path(project.owner, project),
        relative,
    )


# EOF
