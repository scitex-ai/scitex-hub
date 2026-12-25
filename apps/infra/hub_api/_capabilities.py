"""``hub/capabilities``: what can be done on a page, in an app, with a package.

* ``GET /api/v1/hub/capabilities`` — the site: its apps and packages, one line each
* ``GET /api/v1/hub/capabilities?path=/apps/writer/`` — that page's actions first
* ``GET /api/v1/hub/capabilities?scope=app&app=writer&level=1`` — one app's
  actions with the API operation for each
* ``GET /api/v1/hub/capabilities?scope=packages&packages=figrecipe&level=2`` —
  one package's whole skill text

For a person's own agent, our in-site guide and a terminal agent alike. Read
level 0 first (one line per item), then ask for level 1 or 2 of the few items
that matter. Each row gives its ``size_chars`` and an estimated
``size_tokens``; the first row is a summary with the totals, and with what a
``budget`` (characters) gave at level 0 or left out.

An action row says whether it changes data (``changes_data``,
``needs_confirmation``) and, at level 1, the operation that does it (``api``:
method, URL, MCP tool, scope, inputs). An action with ``operation`` null can
only be done in the web page today.

The rows come from app manifests, the API contract and the skills installed
packages ship (``apps.infra.workspace_app.capabilities``). They describe; they
grant nothing. Calling an operation still needs the caller's own credential
and scope, checked by that operation. The answer is the same for every caller.

Every installed package is listed with one line. Its level 1 and 2 text is
given only for the packages the site names (``package_detail_for`` in the
summary). A row whose text names one of our own machines is given at a lower
level, or left out and counted in the summary's ``withheld``.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiField

from ._common import not_found

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "capabilities",
        "list",
        f"{_H}:list_capabilities",
        summary=(
            "What can be done on a page, in an app or with a package: one "
            "line each at level 0, usage at level 1, full text at level 2, "
            "with measured sizes and a size budget"
        ),
        params=(
            ApiField("path", "string", False, "Page path, e.g. /apps/writer/"),
            ApiField("app", "string", False, "App name, e.g. writer"),
            ApiField(
                "scope",
                "string",
                False,
                "site (default): page, apps and packages; page or app: that "
                "app's actions only; packages: packages only",
                enum=("site", "page", "app", "packages"),
            ),
            ApiField("packages", "string", False, "Package names, comma-separated"),
            ApiField("q", "string", False, "Words to search for; best match first"),
            ApiField("level", "integer", False, "0 one line, 1 usage, 2 full text"),
            ApiField("budget", "integer", False, "Most characters to return"),
        ),
        paginated=True,
        default_limit=200,
        max_limit=200,
        public=True,
    ),
    ApiOperation(
        "hub",
        "capabilities",
        "get",
        f"{_H}:get_capability",
        summary="One action, app or package by id, at level 0, 1 or 2",
        params=(
            ApiField("level", "integer", False, "0 one line, 1 usage, 2 full text"),
        ),
        public=True,
    ),
)


def _invalid(field: str, message: str) -> ApiProblem:
    return ApiProblem(
        400,
        "api.invalid_parameter",
        f"{field}: {message}",
        errors=[{"field": field, "code": "invalid", "message": message}],
    )


def _integer(params: dict, field: str, allowed=None):
    value = params.get(field)
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise _invalid(field, "an integer is expected") from None
    if number < 0 or (allowed is not None and number not in allowed):
        raise _invalid(field, "out of range")
    return number


def get_capability(call) -> dict:
    from apps.infra.workspace_app import capabilities

    level = _integer(call.params, "level", capabilities.LEVELS) or 0
    try:
        row = capabilities.row_by_id(str(call.id)[:200], level)
    except LookupError:
        raise not_found() from None
    if row["level"] >= level:
        return row
    return capabilities.measured({**row, "level_note": _why_lower(row)})


def _why_lower(row: dict) -> str:
    """Why *row* is given at a lower level than was asked for."""
    from apps.infra.workspace_app import capabilities

    if row["kind"] == "package":
        given = capabilities.allowed_packages()
        if row["title"] not in given:
            names = ", ".join(sorted(given)) or "no package"
            return (
                "This host gives one line of this package. It gives the whole text "
                f"of: {names}."
            )
    return "More text is not given here: it is too long, or names a machine of ours."


def list_capabilities(call) -> ApiPage:
    from apps.infra.workspace_app import capabilities

    params = call.params
    scope = str(params.get("scope") or "site")
    if scope not in capabilities.SCOPES:
        raise _invalid("scope", "one of site, page, app, packages")
    names = {
        name.strip()
        for name in str(params.get("packages") or "")[:2000].split(",")
        if name.strip()
    }
    try:
        everything = capabilities.rows_for(
            path=str(params.get("path") or "")[:200],
            app=str(params.get("app") or "")[:80],
            scope=scope,
            level=_integer(params, "level", capabilities.LEVELS) or 0,
            budget=_integer(params, "budget"),
            packages=names or None,
            query=str(params.get("q") or "")[:200],
        )
    except LookupError:
        raise not_found() from None
    page = everything[call.offset : call.offset + call.limit]
    return ApiPage(
        page,
        has_more=call.offset + len(page) < len(everything),
        total=len(everything),
    )
