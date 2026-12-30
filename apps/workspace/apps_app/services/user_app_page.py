"""The page of a person's app: data to the Hub, in a frame of its own.

An app's page (``frame.html`` of the starter of ``scitex-sdk``, else
``index_partial.html``) is written by a person, and other people open it. Three things follow, for private (``dev__…``) and published apps alike:

* **It is not run here.** :func:`fill` puts values in the place of
  ``{{ name }}`` and does nothing else: no template engine, no tags, no
  filters, no attributes, no request.
* **It is not part of a Hub page.** The Hub's page holds only a frame
  (:func:`frame`); the app's page is an answer of its own
  (:func:`page_response`) with a ``sandbox`` policy. The browser gives it an
  origin nobody shares, so its scripts have neither the viewer's session nor
  the Hub's page, also when somebody opens its address directly.
* **Its file is the right one** (:func:`read_page`). A private app's page is
  read from the app's own folder, through no link. A published app's page
  is the file of the APPROVED commit in the Hub's git server: what the
  author changes afterwards is not shown before it is approved.

The app's program runs in its author's workspace only
(``dev_app_runner.run_dev_context``); anybody else sees the page without values.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from django.http import HttpResponse
from django.utils.html import escape, format_html
from django.utils.translation import gettext

logger = logging.getLogger(__name__)

#: Template names of apps that are people's files, never the Hub's templates.
TEMPLATE_PREFIX = "apps_app/user_apps/"
#: The page made for the frame first; the other may be a template of a package.
PAGES = ("frame.html", "index_partial.html")
MAX_BYTES = 1024 * 1024

#: No ``allow-same-origin``: with it the frame would be the Hub again. The page
#: may run what is written in it, and load or send nothing.
PAGE_POLICY = "; ".join(
    (
        "sandbox allow-scripts",
        "default-src 'none'",
        "script-src 'unsafe-inline'",
        "style-src 'unsafe-inline'",
        "img-src data:",
        "font-src data:",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'self'",
    )
)

_PLACE = re.compile(r"\{\{\s*([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)\s*\}\}")
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class PageUnavailable(Exception):
    """The page cannot be shown; ``str(exc)`` is a sentence for the viewer."""


@dataclass(frozen=True)
class UserApp:
    """One person's app, as far as this viewer may open it."""

    label: str
    # a private app: its folder, its page in it, its DevInstallation
    project_dir: Optional[Path] = None
    template: Optional[Path] = None
    install: Optional[Any] = None
    # a published app: repository owner and name, approved commit, its module
    approved: Optional[tuple[str, str, str, str]] = None


def is_user_app(module) -> bool:
    return (module.partial_template or "").startswith(TEMPLATE_PREFIX)


def find_app(user, module_name: str) -> Optional[UserApp]:
    """The app *module_name* if *user* may open it, else ``None``."""
    if module_name.startswith("dev__"):
        return _private_app(user, module_name)
    return _published_app(module_name)


def _private_app(user, module_name: str) -> Optional[UserApp]:
    from scitex_sdk.app.paths import find_partial_template, parse_dev_module_name

    from ..models import DevInstallation
    from .dev_app_loader import app_package_dir, resolve_dev_project_dir

    # Whose app it is comes before any reading: a private app is seen only by
    # the person who installed it.
    parsed = parse_dev_module_name(module_name)
    if not parsed:
        return None
    owner, repo = parsed
    install = DevInstallation.objects.filter(
        source_owner=owner, source_repo=repo, user=user, is_enabled=True
    ).first()
    if install is None:
        return None
    project_dir = resolve_dev_project_dir(owner, repo)
    if project_dir is None:
        return None
    templates = app_package_dir(project_dir) / "templates"
    found = (find_partial_template(templates, name) for name in PAGES)
    template = next((page for page in found if page), None)
    if template is None:
        return None
    return UserApp(install.label or repo, project_dir, template, install)


def _published_app(module_name: str) -> Optional[UserApp]:
    from ..models import AppsModule

    row = (
        AppsModule.objects.filter(
            module_name=module_name, visibility="public", project__isnull=False
        )
        .select_related("project__owner")
        .first()
    )
    if row is None:
        return None
    owner, repo = row.project.owner.username, row.project.slug
    return UserApp(
        row.label or module_name,
        approved=(owner, repo, row.approved_commit, row.module_name),
    )


def read_page(app: UserApp) -> str:
    """The text of the app's page."""
    if app.approved is not None:
        return _approved_page(*app.approved)
    return _own_page(app)


def _approved_page(owner: str, repo: str, commit: str, module: str) -> str:

    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise PageUnavailable(gettext("This app has no approved page."))
    # The starter keeps its package in a folder of its own; older apps do not.
    folders = (f"{module}/templates/{module}", f"templates/{module}")
    for name in PAGES:
        for folder in folders:
            page = _file_at(owner, repo, commit, f"{folder}/{name}")
            if page is not None:
                return page
    raise PageUnavailable(gettext("This app's page cannot be read."))


def _file_at(owner: str, repo: str, commit: str, path: str) -> Optional[str]:
    from apps.infra.gitea_app.api_client import GiteaClient

    try:
        found = GiteaClient().get_file_contents(owner, repo, path, ref=commit)
        # A link is no page: what it points to was not looked at as one.
        if found.get("type") != "file" or int(found.get("size") or 0) > MAX_BYTES:
            raise ValueError("not a page")
        return base64.b64decode(found["content"]).decode("utf-8")
    except Exception as exc:  # the git server, its answer, or the file
        logger.info("no page at %s/%s %s %s: %s", owner, repo, commit, path, exc)
        return None


def _own_page(app: UserApp) -> str:
    """Every step is opened relative to the one before and through no link, so
    nothing outside the app's folder is read."""
    try:
        *folders, name = app.template.relative_to(app.project_dir).parts
        at = os.open(app.project_dir, _FOLDER)
        try:
            for folder in folders:
                below = os.open(folder, _FOLDER, dir_fd=at)
                os.close(at)
                at = below
            fd = os.open(name, _FILE, dir_fd=at)
        finally:
            os.close(at)
        with os.fdopen(fd, "rb") as page:
            info = os.fstat(page.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                raise OSError("not a page")
            return page.read(MAX_BYTES).decode("utf-8")
    except (OSError, ValueError) as exc:  # ValueError: outside, or not UTF-8
        raise PageUnavailable(gettext("This app's page cannot be read.")) from exc


def fill(page: str, values: dict) -> str:
    """*page* with each ``{{ name }}`` replaced by the escaped value.

    ``a.b`` looks up ``b`` in a dictionary or a list, never an attribute. A
    name without a value becomes nothing. One pass: a value that itself looks
    like a place is left as text.
    """
    if "{%" in page:
        raise PageUnavailable(
            gettext(
                "This app's page uses template tags ({% … %}). The Hub does not "
                "run them; use {{ name }} for values and a script for the rest."
            )
        )
    return _PLACE.sub(lambda place: _shown(values, place[1]), page)


def _shown(values: Any, name: str) -> str:
    for part in name.split("."):
        if type(values) is dict:
            values = values.get(part)
        elif type(values) is list and part.isdecimal() and len(part) < 10:
            values = values[int(part)] if int(part) < len(values) else None
        else:
            return ""
    if values is None:
        return ""
    if type(values) is str:
        return escape(values)
    return escape(json.dumps(values, ensure_ascii=False))


def frame(label: str, address: str) -> HttpResponse:
    """The part of the Hub's page that shows the app's page at *address*."""
    return HttpResponse(
        format_html(
            '<iframe class="user-app-frame" sandbox="allow-scripts" '
            'referrerpolicy="no-referrer" title="{}" src="{}" '
            'style="border:0;width:100%;height:100%;min-height:75vh;background:#fff"></iframe>',
            label,
            address,
        )
    )


def page_response(html: str, status: int = 200) -> HttpResponse:
    """*html* as an answer that has no part in the Hub's session."""
    response = HttpResponse(html, status=status)
    response["Content-Security-Policy"] = PAGE_POLICY
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    response["Cache-Control"] = "no-store"
    return response


def message_response(sentence: str, status: int = 200) -> HttpResponse:
    """A sentence of the Hub in the place of the app's page."""
    return page_response(
        format_html(
            '<p style="font:16px/1.6 sans-serif;padding:2rem;max-width:40rem">{}</p>',
            sentence,
        ),
        status,
    )


# EOF
