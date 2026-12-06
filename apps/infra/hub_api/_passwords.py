"""``hub/passwords``: generate passwords over /api/v1/hub/passwords/generate.

* ``POST /api/v1/hub/passwords/generate`` — random passwords (public)

    curl -X POST https://scitex.ai/api/v1/hub/passwords/generate
    curl -X POST https://scitex.ai/api/v1/hub/passwords/generate -d length=40 -d count=3

This operation generates ON THE SERVER, with ``scitex_security.password``
(Python ``secrets``; the generator, its rules and the request checks live in
that package, the Hub adds the HTTP operation), and returns
the values once over HTTPS. The Hub does not store them and does not log them:
the handler writes nothing, the usage record holds sizes and timings only, and
every /api/v1/ answer carries ``Cache-Control: no-store``
(``config.api_no_store``). ``tests/apps/hub_api/test_passwords_generate.py``
checks each of these.

A caller who does not want the value to cross a network generates locally
instead: the page ``/apps/tools/generate-password/`` runs in the browser, and
``GET /api/v1/hub/password-rules`` gives the rules and reference code.

Parameters mirror the page (all optional; defaults in
``apps.workspace.tools_app.password``): ``length``, ``classes``,
``allowed_symbols``, ``avoid_lookalikes``, ``count``. Every enabled class
appears at least once in each password. No scope: anonymous callers share the
public rate bucket per IP address.
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiField

_H = __name__

OPERATIONS = (
    ApiOperation(
        "hub",
        "passwords",
        "generate",
        f"{_H}:generate_passwords",
        summary=(
            "Generate random passwords on the server (Python secrets) and "
            "return them once over HTTPS; nothing is stored or logged"
        ),
        params=(
            ApiField(
                "length",
                "integer",
                False,
                "Characters per password, 8 to 128 (default 32)",
            ),
            ApiField(
                "classes",
                "array",
                False,
                "Character classes to use, from lower, upper, digits, symbols (default: all four)",
            ),
            ApiField(
                "allowed_symbols",
                "string",
                False,
                "The symbols to draw from, to match a site's rules (default !@.?_)",
            ),
            ApiField(
                "avoid_lookalikes",
                "boolean",
                False,
                "Leave out characters that look alike: 0 O o 1 l I | (default false)",
            ),
            ApiField(
                "count", "integer", False, "How many passwords, 1 to 10 (default 1)"
            ),
        ),
        item=False,
        read_only=True,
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


def generate_passwords(call) -> dict:
    from scitex_security.password import PasswordRuleError, generate

    params = call.params
    try:
        return generate(
            length=params.get("length"),
            count=params.get("count"),
            classes=params.get("classes"),
            allowed_symbols=params.get("allowed_symbols"),
            avoid_lookalikes=params.get("avoid_lookalikes"),
        )
    except PasswordRuleError as exc:
        raise _invalid(exc.field, exc.message) from exc
