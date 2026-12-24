#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What can be done on a page, in an app, with a package: one registry, derived.

Three sources, one row shape:

``action``   an app declares it in its ``manifest.json``::

                 "actions": [
                   {"id": "create-project",
                    "title": "Create a project",
                    "description": "Start a project with its own files.",
                    "operation": "hub.projects.create"}
                 ]

             ``operation`` is an operation id of the API contract (scitex-sdk
             ``api_ops``). Method, URL, MCP tool, scope, inputs and whether
             the action changes data are READ from that operation, never
             restated. Without ``operation`` the action exists only in the
             web page today: those rows are the list of API gaps.
``app``      one row per app, from its manifest (label, ``ai_hint``).
``package``  one row per installed package skill (``capability_packages``).

Three levels, so a reader takes only what it needs (level 0 first):

=====  ==========================  ============================
level  action                      package
=====  ==========================  ============================
0      title, one sentence, the    name and the header's
       operation id                [WHAT] sentence
1      + ``api`` (method, URL,     + the whole header and the
       MCP tool, scope, inputs)    skill index (``detail``)
2      as level 1                  + every topic file
=====  ==========================  ============================

A row leaves out the fields that are null (and ``on_this_page`` and
``needs_confirmation`` when false), so a level-0 row stays short. Every
row carries its measured size. A budget keeps the answer small: rows
are taken in priority order (this page, apps, packages); one that does not
fit at the requested level is given at level 0, and left out if that does not
fit either. The first row is always a summary with the totals.
"""

from __future__ import annotations

import json
import re

from django.conf import settings
from django.urls import Resolver404, resolve
from django.utils.translation import gettext, pgettext

from . import capability_guard, capability_packages
from .registry import ModuleConfig, get_all_modules, get_module

API_PATH = "/api/v1/hub/capabilities"
SCOPES = ("site", "page", "app", "packages")
LEVELS = (0, 1, 2)
MAX_TITLE = 80
MAX_DESCRIPTION = 200
DEFAULT_BUDGET = 24_000
MAX_BUDGET = 400_000
#: Characters per token used for ``size_tokens``: an estimate, not a count.
CHARS_PER_TOKEN = 4
_CONTROL = re.compile(r"[\x00-\x1f\x7f<>`]")

#: A row leaves out a field that is null, and these when they are false:
#: one line per item must stay one line.
OMITTED_WHEN_FALSE = ("on_this_page", "needs_confirmation")

_OPERATIONS: dict | None = None
#: Package rows by level and settings (cached per process, like the skills
#: they are made of): building them reads megabytes, too much for a request.
_PACKAGE_ROWS: dict = {}


def _clean(value, limit: int) -> str:
    text = _CONTROL.sub(" ", str(value or ""))
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def default_budget() -> int:
    """Characters an answer may hold when the request names no budget."""
    return int(
        getattr(settings, "SCITEX_HUB_CAPABILITIES_BUDGET_CHARS", DEFAULT_BUDGET)
    )


def allowed_packages() -> set:
    """Skill names whose level 1 and 2 text is served; none unless named."""
    return set(getattr(settings, "SCITEX_HUB_CAPABILITIES_PACKAGES", None) or ())


def _held(withheld: set | None, capability_id: str) -> None:
    if withheld is not None:
        withheld.add(capability_id)


def operation_index() -> dict:
    """Every operation this Hub serves, by operation id (cached per process)."""
    global _OPERATIONS
    if _OPERATIONS is None:
        from scitex_sdk.app import api_serve
        from scitex_sdk.app.api_ops import operations

        from apps.infra.hub_api import PLUGIN

        plugins = [PLUGIN] + [plugin for _ref, plugin in api_serve.admitted_plugins()]
        _OPERATIONS = {
            op.operation_id: op for plugin in plugins for op in operations(plugin)
        }
    return _OPERATIONS


def api_of(operation) -> dict:
    """The API facts of an action, read from its operation."""
    inputs = []
    if operation.id_param:
        inputs.append(
            {
                "name": operation.id_param,
                "type": "string",
                "required": True,
                "description": "Id in the URL path",
            }
        )
    for item in operation.request_fields():
        inputs.append(
            {
                "name": item.name,
                "type": item.type,
                "required": bool(item.required),
                "description": item.description,
            }
        )
    return {
        "operation_id": operation.operation_id,
        "method": operation.method,
        "url": operation.url,
        "mcp_tool": operation.mcp_name,
        "scope": None if operation.public else operation.scope,
        "project_scoped": bool(operation.project_scoped),
        "inputs": inputs,
    }


def app_for_path(path: str) -> ModuleConfig | None:
    """The app a page belongs to: longest URL prefix, else its URL namespace."""
    best, best_len = None, 0
    for module in get_all_modules():
        url = module.get_url().rstrip("/")
        if url and (path == url or path.startswith(url + "/")) and len(url) > best_len:
            best, best_len = module, len(url)
    if best is not None:
        return best
    try:
        namespaces = set(resolve(path).namespaces)
    except Resolver404:
        return None
    for module in get_all_modules():
        if namespaces.intersection(module.page_namespaces):
            return module
    return None


def _row(**fields) -> dict:
    row = {
        "id": "",
        "kind": "",
        "app": None,
        "title": "",
        "description": "",
        "page_url": None,
        "on_this_page": False,
        "changes_data": None,
        "needs_confirmation": False,
        "operation": None,
        "api": None,
        "detail": None,
        "relations": None,
        "level": 0,
    }
    row.update(fields)
    return measured(row)


def relations_of(module: ModuleConfig, declared: dict, operation) -> dict:
    """Typed links of an action: where it belongs, what it takes and gives, what follows.

    ``needs`` and ``produces`` are read from the operation; ``next`` is the
    manifest's own ``next`` list (ids of the actions that usually follow).
    """
    needs, produces = [], None
    if operation is not None:
        if operation.id_param:
            needs.append(operation.id_param)
        needs.extend(f.name for f in operation.request_fields() if f.required)
        response = getattr(operation, "response", None)
        produces = getattr(response, "name", None)
    return {
        "belongs_to": module.name,
        "needs": needs,
        "produces": produces,
        "next": list(declared.get("next", [])),
    }


def measured(row: dict) -> dict:
    """``row`` with its own size: characters of its JSON, and a token estimate."""
    body = {
        k: v
        for k, v in row.items()
        if k not in ("size_chars", "size_tokens")
        and v is not None
        and not (k in OMITTED_WHEN_FALSE and v is False)
    }
    chars = len(json.dumps(body, ensure_ascii=False, separators=(",", ":")))
    return {**body, "size_chars": chars, "size_tokens": -(-chars // CHARS_PER_TOKEN)}


def _localized(text) -> str:
    """A manifest string in the active language, when the catalog has it."""
    return gettext(text) if isinstance(text, str) and text else (text or "")


def _app_name(label) -> str:
    """An app's label in the active language, as the launcher and sidebar show it."""
    return pgettext("app name", label) if isinstance(label, str) and label else ""


def action_rows(
    module: ModuleConfig, level: int = 0, *, on_this_page=False, withheld=None
) -> list:
    """The declared actions of ``module`` that ``capability_guard`` passes.

    An action whose operation this Hub does not serve is left out: the app's
    API package is not installed here, so the action is not available here.
    """
    index = operation_index()
    rows = []
    for declared in module.actions:
        operation = None
        if declared.get("operation"):
            operation = index.get(declared["operation"])
            if operation is None:
                continue
        changes = operation.access == "write" if operation else None
        cap_id = f"{module.name}.{declared['id']}"
        row = capability_guard.highest_clean(
            lambda lv: _row(
                id=cap_id,
                kind="action",
                app=module.name,
                # In the user's language when the catalog has the app's text
                # (manifest strings are marked in the app's i18n_strings.py).
                title=_clean(_localized(declared.get("title")), MAX_TITLE),
                description=_clean(
                    _localized(declared.get("description")), MAX_DESCRIPTION
                ),
                page_url=module.get_url(),
                on_this_page=on_this_page,
                changes_data=changes,
                needs_confirmation=bool(changes),
                operation=operation.operation_id if operation else None,
                api=api_of(operation) if operation and lv >= 1 else None,
                relations=(
                    relations_of(module, declared, operation) if lv >= 1 else None
                ),
                level=lv,
            ),
            level,
        )
        if row is None:
            _held(withheld, cap_id)
        else:
            rows.append(row)
    return rows


def app_rows(level: int = 0, *, current: str = "", withheld=None) -> list:
    """One row per public app that ``capability_guard`` passes."""
    rows = []
    for module in public_modules():
        row = _row(
            id=module.name,
            kind="app",
            app=module.name,
            # In the user's language when the catalog has the app's text
            # (manifest label and ai_hint are marked in an i18n_strings.py).
            title=_clean(_app_name(module.label), MAX_TITLE),
            description=_clean(_localized(module.ai_hint), MAX_DESCRIPTION),
            page_url=module.get_url(),
            on_this_page=module.name == current,
            level=level,
        )
        if capability_guard.is_internal(row):
            _held(withheld, module.name)
        else:
            rows.append(row)
    return rows


def package_row(name: str, skill: dict, level: int) -> dict | None:
    """One skill's row at the highest level up to ``level`` that is clean."""
    what = capability_packages.what_of(skill["description"])
    # One topic that names a machine of ours keeps back that topic, not the text.
    held = [
        topic
        for topic, text in skill["topics"]
        if level >= 2 and capability_guard.is_internal({"text": f"{topic} {text}"})
    ]
    return capability_guard.highest_clean(
        lambda lv: _row(
            id=f"package.{name}",
            kind="package",
            title=name,
            description=_clean(what, MAX_DESCRIPTION),
            detail=capability_packages.detail(skill, lv, held),
            topics_left_out=len(held) if lv >= 2 and held else None,
            level=lv,
        ),
        level,
    )


def _all_package_rows(level: int) -> dict:
    """Every installed package's row (or none) by skill name, cached.

    A package the deployment does not name is given at level 0 only.
    """
    allowed = allowed_packages()
    key = (level, frozenset(allowed), capability_guard.denied_hosts())
    if key not in _PACKAGE_ROWS:
        _PACKAGE_ROWS[key] = {
            name: package_row(name, skill, level if name in allowed else 0)
            for name, skill in capability_packages.skills().items()
        }
    return _PACKAGE_ROWS[key]


def package_rows(level: int = 0, names: set | None = None, withheld=None) -> list:
    rows = []
    for name, row in _all_package_rows(level).items():
        if names and name not in names:
            continue
        if row is None:
            _held(withheld, f"package.{name}")
        else:
            rows.append(dict(row))
    return rows


def public_modules() -> list:
    return [m for m in get_all_modules() if m.visibility == "public"]


def current_app(path: str = "", app: str = "") -> ModuleConfig | None:
    """The public app ``app`` names or ``path`` is on. ``LookupError`` if unknown."""
    if app:
        module = get_module(app)
        if module is None or module.visibility != "public":
            raise LookupError(app)
        return module
    module = app_for_path(path) if path.startswith("/") else None
    return module if module is not None and module.visibility == "public" else None


def every_row(level: int = 0) -> list:
    """Every action, app and package of the site, whatever the page."""
    rows = []
    for module in public_modules():
        rows.extend(action_rows(module, level))
    rows.extend(app_rows(level))
    rows.extend(package_rows(level))
    return rows


def row_by_id(capability_id: str, level: int = 0) -> dict:
    """One row by its id. ``LookupError`` if there is none.

    No answer is larger than ``MAX_BUDGET``: a row too large at ``level`` is
    given at the highest level that fits, and its ``level`` says which.
    """
    for wanted in range(level, -1, -1):
        row = next((r for r in every_row(wanted) if r["id"] == capability_id), None)
        if row is None:
            break
        if row["size_chars"] <= MAX_BUDGET or wanted == 0:
            return row
    raise LookupError(capability_id)


def matching(pairs: list, query: str) -> list:
    """The pairs whose id, title or sentence holds a word of ``query``, best first.

    Plain word match over the level-0 text: no model, no index to maintain.
    """
    words = set(re.findall(r"[a-z0-9]+", query.lower()))
    if not words:
        return pairs
    scored = []
    for position, (full, short) in enumerate(pairs):
        text = f"{short['id']} {short['title']} {short['description']}".lower()
        found = set(re.findall(r"[a-z0-9]+", text))
        score = len(words & found)
        if score:
            scored.append((-score, position, full, short))
    return [(full, short) for _score, _position, full, short in sorted(scored)]


def candidates(
    path="", app="", scope="site", level=0, packages=None, query="", withheld=None
) -> list:
    """Rows in priority order, each as ``(row at level, row at level 0)``."""
    module = current_app(path, app)
    name = module.name if module else ""
    held = withheld
    groups = []
    if module is not None and scope in ("site", "page", "app"):
        groups.append(
            lambda lv: action_rows(module, lv, on_this_page=True, withheld=held)
        )
    if scope == "site" and query:
        # A search of the site looks at every app's actions, not this page's only.
        groups.append(
            lambda lv: [
                row
                for m in public_modules()
                if m.name != name
                for row in action_rows(m, lv, withheld=held)
            ]
        )
    if scope == "site":
        groups.append(lambda lv: app_rows(lv, current=name, withheld=held))
    if scope in ("site", "packages"):
        groups.append(lambda lv: package_rows(lv, packages, held))
    pairs = []
    for group in groups:
        full = group(level)
        pairs.extend(zip(full, group(0) if level else full))
    return matching(pairs, query) if query else pairs


def within_budget(pairs: list, budget: int) -> tuple:
    """``(rows, degraded ids, dropped ids)`` that fit ``budget`` characters."""
    rows, degraded, dropped, used = [], [], [], 0
    for full, short in pairs:
        if used + full["size_chars"] <= budget:
            rows.append(full)
            used += full["size_chars"]
        elif used + short["size_chars"] <= budget:
            rows.append(short)
            used += short["size_chars"]
            if short is not full:
                degraded.append(short["id"])
        else:
            dropped.append(full["id"])
    return rows, degraded, dropped


def rows_for(
    path="", app="", scope="site", level=0, budget=None, packages=None, query=""
) -> list:
    """The summary row, then the rows that fit the budget."""
    budget = min(default_budget() if budget is None else budget, MAX_BUDGET)
    withheld: set = set()
    rows, degraded, dropped = within_budget(
        candidates(path, app, scope, level, packages, query, withheld), budget
    )
    chars = sum(row["size_chars"] for row in rows)
    counts: dict = {}
    for row in rows:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    summary = {
        "id": "summary",
        "kind": "summary",
        "scope": scope,
        "level": level,
        "budget_chars": budget,
        "items": len(rows),
        "items_by_kind": counts,
        "size_chars": chars,
        "size_tokens": -(-chars // CHARS_PER_TOKEN),
        "tokens_are_estimated": True,
        "given_at_level_0": degraded,
        "left_out": dropped,
        "withheld": len(withheld),
        "package_detail": (
            "Level 1 and 2 text of a package is given only for the packages "
            "in package_detail_for; every other package stays at level 0."
        ),
        "package_detail_for": sorted(allowed_packages()),
    }
    return [summary] + rows


# EOF
