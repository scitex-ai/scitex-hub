"""``hub/docks``: the API docks this Hub serves, over /api/v1/hub/docks (row #44).

* ``GET /api/v1/hub/docks`` — one row per dock (contract §3.5-§3.6)

A row is a dock the Hub mounted (``docked``) or one it refused to mount
(``refused``), so a refusal is visible instead of a silently missing
endpoint. The sources are, in order:

* the Hub's own dock (:data:`~apps.infra.hub_api.HUB_REF`);
* every trusted ``scitex.apis`` plugin the SDK admits
  (``scitex_sdk.app.api_serve.admitted_plugins``);
* every entry of ``scitex_sdk.app.api_serve.REFUSED``, whose message carries
  the rule id as a ``[API-XXXX]`` prefix (``refusal_rule``).

All docks run in the Hub's process (``mode`` ``in_process``). The rows are
computed once per process and cached: admission imports every leaf module,
and the set cannot change without a restart. Scope ``hub:docks:read``.
"""

from __future__ import annotations

import re

from scitex_sdk.app import api_serve
from scitex_sdk.app.api_exec import ApiPage
from scitex_sdk.app.api_ops import ApiOperation, operations
from scitex_sdk.app.api_plugin import discover_api_plugins

_H = __name__
#: ``[API-D003] scitex-foo contract 2 not supported`` -> ``API-D003``.
_RULE = re.compile(r"^\s*\[(API-[A-Z0-9]+)\]\s*")

OPERATIONS = (
    ApiOperation(
        "hub",
        "docks",
        "list",
        f"{_H}:list_docks",
        summary="The API docks this Hub serves, and the ones it refused",
        paginated=True,
        default_limit=50,
        max_limit=200,
    ),
)

_ROWS: list | None = None


def docked_row(ref, plugin) -> dict:
    return {
        "id": plugin.id,
        "distribution": ref.distribution,
        "api_version": plugin.api_version,
        "contract": plugin.contract,
        "operation_count": len(operations(plugin)),
        "mode": "in_process",
        "state": "docked",
        "refusal_rule": None,
        "refusal_message": None,
    }


def refused_row(name: str, message: str, distribution: str) -> dict:
    match = _RULE.match(message)
    return {
        "id": name,
        "distribution": distribution,
        "api_version": None,
        "contract": None,
        "operation_count": 0,
        "mode": "in_process",
        "state": "refused",
        "refusal_rule": match.group(1) if match else None,
        "refusal_message": message,
    }


def compute_rows() -> list:
    """Every dock row, the Hub's own first (uncached; see :func:`rows`)."""
    from . import HUB_REF, PLUGIN

    out = [docked_row(HUB_REF, PLUGIN)]
    seen = {PLUGIN.id}
    for ref, plugin in api_serve.admitted_plugins():
        if plugin.id not in seen:
            seen.add(plugin.id)
            out.append(docked_row(ref, plugin))
    distributions = {ref.name: ref.distribution for ref in discover_api_plugins()}
    for name, message in sorted(api_serve.REFUSED.items()):
        if name not in seen:
            seen.add(name)
            out.append(refused_row(name, str(message), distributions.get(name, "")))
    return out


def rows() -> list:
    global _ROWS
    if _ROWS is None:
        _ROWS = compute_rows()
    return _ROWS


def list_docks(call) -> ApiPage:
    everything = rows()
    page = everything[call.offset : call.offset + call.limit]
    return ApiPage(
        page,
        has_more=call.offset + len(page) < len(everything),
        total=len(everything),
    )
