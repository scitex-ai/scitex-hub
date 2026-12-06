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

from . import capability_packages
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
_ID = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f<>`]")

#: A row leaves out a field that is null, and these when they are false:
#: one line per item must stay one line.
OMITTED_WHEN_FALSE = ("on_this_page", "needs_confirmation")

_OPERATIONS: dict | None = None
#: Package rows by level (cached per process, like the skills they are made
#: of): building them measures megabytes of text, too much for every request.
_PACKAGE_ROWS: dict = {}


def _clean(value, limit: int) -> str:
    text = _CONTROL.sub(" ", str(value or ""))
    return " ".join(text.split())[:limit]


def default_budget() -> int:
    """Characters an answer may hold when the request names no budget."""
    return int(
        getattr(settings, "SCITEX_HUB_CAPABILITIES_BUDGET_CHARS", DEFAULT_BUDGET)
    )


def allowed_packages() -> set | None:
    """Skill names this deployment serves; ``None`` serves every installed one."""
    names = getattr(settings, "SCITEX_HUB_CAPABILITIES_PACKAGES", None)
    return set(names) if names else None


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


def action_rows(module: ModuleConfig, level: int = 0, *, on_this_page=False) -> list:
    """The declared actions of ``module``.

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
        rows.append(
            _row(
                id=f"{module.name}.{declared['id']}",
                kind="action",
                app=module.name,
                title=_clean(declared.get("title"), MAX_TITLE),
                description=_clean(declared.get("description"), MAX_DESCRIPTION),
                page_url=module.get_url(),
                on_this_page=on_this_page,
                changes_data=changes,
                needs_confirmation=bool(changes),
                operation=operation.operation_id if operation else None,
                api=api_of(operation) if operation and level >= 1 else None,
                relations=(
                    relations_of(module, declared, operation) if level >= 1 else None
                ),
                level=level,
            )
        )
    return rows


def app_row(module: ModuleConfig, level: int = 0, *, on_this_page=False) -> dict:
    return _row(
        id=module.name,
        kind="app",
        app=module.name,
        title=_clean(module.label, MAX_TITLE),
        description=_clean(module.ai_hint, MAX_DESCRIPTION),
        page_url=module.get_url(),
        on_this_page=on_this_page,
        level=level,
    )


def _all_package_rows(level: int) -> dict:
    """Every installed package's row at ``level``, by skill name (cached)."""
    if level not in _PACKAGE_ROWS:
        _PACKAGE_ROWS[level] = {
            name: _row(
                id=f"package.{name}",
                kind="package",
                title=name,
                description=_clean(
                    capability_packages.what_of(skill["description"]), MAX_DESCRIPTION
                ),
                detail=capability_packages.detail(skill, level),
                level=level,
            )
            for name, skill in capability_packages.skills().items()
        }
    return _PACKAGE_ROWS[level]


def package_rows(level: int = 0, names: set | None = None) -> list:
    allowed = allowed_packages()
    return [
        dict(row)
        for name, row in _all_package_rows(level).items()
        if (allowed is None or name in allowed) and (not names or name in names)
    ]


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
    rows.extend(app_row(m, level) for m in public_modules())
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


def candidates(path="", app="", scope="site", level=0, packages=None, query="") -> list:
    """Rows in priority order, each as ``(row at level, row at level 0)``."""
    module = current_app(path, app)
    name = module.name if module else ""
    groups = []
    if module is not None and scope in ("site", "page", "app"):
        groups.append(lambda lv: action_rows(module, lv, on_this_page=True))
    if scope == "site" and query:
        # A search of the site looks at every app's actions, not this page's only.
        groups.append(
            lambda lv: [
                row
                for m in public_modules()
                if m.name != name
                for row in action_rows(m, lv)
            ]
        )
    if scope == "site":
        groups.append(
            lambda lv: [
                app_row(m, lv, on_this_page=m.name == name) for m in public_modules()
            ]
        )
    if scope in ("site", "packages"):
        groups.append(lambda lv: package_rows(lv, packages))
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
    rows, degraded, dropped = within_budget(
        candidates(path, app, scope, level, packages, query), budget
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
    }
    return [summary] + rows


def declaration_problems() -> list:
    """What is wrong with the declared actions; empty when all is well."""
    index = operation_index()
    problems = []
    known = {
        f"{m.name}.{d.get('id')}" for m in get_all_modules() for d in m.actions
    }
    for module in get_all_modules():
        seen = set()
        for declared in module.actions:
            where = f"{module.name}: {declared.get('id')!r}"
            cap_id = declared.get("id", "")
            if not isinstance(cap_id, str) or not _ID.match(cap_id):
                problems.append(f"{where}: id must be lowercase kebab-case")
            if cap_id in seen:
                problems.append(f"{where}: id declared twice")
            seen.add(cap_id)
            for key, limit in (("title", MAX_TITLE), ("description", MAX_DESCRIPTION)):
                text = declared.get(key, "")
                if not text or len(text) > limit:
                    problems.append(f"{where}: {key} must be 1..{limit} characters")
            unknown = set(declared) - {
                "id",
                "title",
                "description",
                "operation",
                "next",
            }
            if unknown:
                problems.append(f"{where}: unknown keys {sorted(unknown)}")
            for following in declared.get("next", []):
                if following not in known:
                    problems.append(f"{where}: next {following!r} is not declared")
            operation = declared.get("operation")
            if operation and operation not in index:
                problems.append(f"{where}: operation {operation!r} is not served")
    return problems


def prompt_lines(path: str) -> str:
    """The page's actions as lines of chat context; empty when none."""
    module = current_app(path)
    if module is None:
        return ""
    index = operation_index()
    lines = []
    for row in action_rows(module, 0, on_this_page=True):
        operation = index.get(row.get("operation"))
        how = f"{operation.method} {operation.url}" if operation else "in the page only"
        note = "; changes data, ask the user first" if row.get("changes_data") else ""
        lines.append(f"- {row['title']}: {row['description']} ({how}{note})")
    if not lines:
        return ""
    label = _clean(module.label, MAX_TITLE)
    return f"## What the user can do on this page ({label})\n" + "\n".join(lines)


# EOF
