"""``hub/passwords``: generate passwords over /api/v1/hub/passwords/generate.

* ``POST /api/v1/hub/passwords/generate`` — random passwords (public)

    curl -X POST https://scitex.ai/api/v1/hub/passwords/generate
    curl -X POST https://scitex.ai/api/v1/hub/passwords/generate -d length=40 -d count=3

This operation generates ON THE SERVER, with Python ``secrets``, and returns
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


def _in_range(params: dict, field: str, limits: dict) -> int:
    value = params.get(field, limits["default"])
    if not limits["min"] <= value <= limits["max"]:
        raise _invalid(field, f"must be {limits['min']} to {limits['max']}")
    return value


def generate_passwords(call) -> dict:
    from apps.workspace.tools_app.password import reference, rules

    rule_set = rules()
    names = [c["name"] for c in rule_set["classes"]]
    params = call.params
    length = _in_range(params, "length", rule_set["length"])
    count = _in_range(params, "count", rule_set["count"])
    classes = params.get(
        "classes", [c["name"] for c in rule_set["classes"] if c["default"]]
    )
    unknown = [c for c in classes if c not in names]
    if unknown or not classes:
        raise _invalid("classes", f"use one or more of {', '.join(names)}")
    options = {name: name in classes for name in names}
    if "allowed_symbols" in params:
        options["allowed_symbols"] = params["allowed_symbols"]
    options["avoid_look_alike"] = params.get(
        "avoid_lookalikes", rule_set["look_alike"]["default"]
    )
    alphabets = reference.class_alphabets(**options)
    if len(alphabets) < len(classes):
        # A class left with no character (e.g. symbols with none allowed)
        # cannot appear "at least once"; say so instead of dropping it.
        raise _invalid(
            "allowed_symbols",
            f"give at least one of {rule_set['symbols_allowed']}",
        )
    return {
        "passwords": [
            reference.generate_password(length, **options) for _ in range(count)
        ],
        "entropy_bits": round(reference.entropy_bits(alphabets, length), 1),
        "length": length,
        "count": count,
        "classes": [name for name in names if name in classes],
    }
