"""An app's entry in the store belongs to its author and its project.

Whoever submits an app asks here first, on every way there is: the site, the
command line, the page of a project. An entry is found by its project. A name is
one person's from the first submission on, and the names of the Hub's own apps
are never given away, also when no entry of theirs exists yet.
"""

from __future__ import annotations

import re

from django.utils.translation import gettext as _

from ..models import AppsModule


class NotAvailable(Exception):
    """Refused; ``str()`` is for the person, and names no owner."""

    def __init__(self):
        super().__init__(
            _("This name is not available for an app. Choose another name.")
        )


def _plain(name: str) -> str:
    """One spelling for ``live-paper``, ``Live_Paper`` and ``live_paper_app``."""
    plain = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    return plain.removesuffix("_app") or plain


def _names_of_the_hub() -> set[str]:
    """The apps of the menu and every installed Django app."""
    from django.apps import apps

    from apps.infra.workspace_app.registry import get_module_names

    names = get_module_names() | {config.label for config in apps.get_app_configs()}
    return {_plain(name) for name in names}


def _is_own(entry, project) -> bool:
    if entry.is_builtin:
        return False
    if entry.project_id is None:  # its project was deleted
        return entry.author_id == project.owner_id
    return entry.project_id == project.pk


def entry_for(project, module_name: str):
    """The entry of ``project`` to write into, a new unsaved one when it has none.

    Raises :class:`NotAvailable` when the name, or the project's place among the
    submitted repositories (which is its short name), belongs to another one.
    """
    wanted, slug = _plain(module_name), _plain(project.slug)
    own = same_name = None
    for entry in AppsModule.objects.select_related("project"):
        named_so = _plain(entry.module_name) == wanted
        if _is_own(entry, project):
            if entry.project_id == project.pk:
                own = entry
            elif named_so:
                same_name = entry
            continue
        same_place = entry.project is not None and _plain(entry.project.slug) == slug
        if named_so or same_place:
            raise NotAvailable
    found = own or same_name
    if found is None or _plain(found.module_name) != wanted:
        if not wanted or {wanted, slug} & _names_of_the_hub():
            raise NotAvailable
    entry = found or AppsModule()
    entry.module_name = module_name
    entry.project = project
    entry.author = project.owner
    return entry


__all__ = ["NotAvailable", "entry_for"]
