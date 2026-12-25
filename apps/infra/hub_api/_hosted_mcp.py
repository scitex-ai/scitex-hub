"""The Hub's hosted MCP endpoint: the SDK's, with the Hub's own rules.

REST refuses the API of an app kept to an audience in the caller hook, by the
request's path. Every MCP call has the same path, so the rule is applied to
the tool here: a caller outside the audience neither sees nor calls it, and
the answer is the one for a tool that does not exist.

The answers of a claim check pass :mod:`._outbound`, and every answer passes
:mod:`._faults` (whose fault a failure was), as they do over REST.
"""

from __future__ import annotations

import json
import uuid

from scitex_sdk.app._api_mcp_hosted._wire import INVALID_PARAMS, RpcError
from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_mcp_http import HostedMcp

from . import _faults, _outbound, _paper_years
from ._common import full_address


def _missing_id(spec, params) -> ApiProblem | None:
    """The problem of a call without the id its operation is about.

    REST has the id in the address. Over MCP it is an argument, and scitex-sdk
    0.5.34 looks for the thing without a name: "not found".
    """
    name = spec.operation.id_param
    arguments = params.get("arguments")
    given = arguments if isinstance(arguments, dict) else {}
    if not name or given.get(name) not in (None, ""):
        return None
    return ApiProblem(
        400,
        "api.missing_parameter",
        f"missing required parameter(s): {name}",
        errors=[{"field": name, "code": "required", "message": "required"}],
    )


def _refused(problem: ApiProblem) -> dict:
    """The tool result of a call that did not run."""
    request_id = uuid.uuid4().hex
    return {
        "structuredContent": problem.body(request_id),
        "isError": True,
        "_meta": {"request_id": request_id, "status": problem.status},
    }


class HubMcp(HostedMcp):
    """:class:`HostedMcp` without the tools hidden from the caller."""

    def _hidden(self, caller) -> frozenset:
        from apps.workspace.apps_app.services.app_audience import hidden_api_packages

        packages = {spec.operation.package for spec in self.specs.values()}
        return hidden_api_packages(packages, caller.user)

    def _authenticate(self, request, hooks):
        """A key that is not known: say so, and where keys are made."""
        try:
            return super()._authenticate(request, hooks)
        except ApiProblem as problem:
            if problem.status != 401 or not request.headers.get("authorization"):
                raise
            from django.urls import reverse

            page = full_address(reverse("accounts_app:api_keys"))
            said = {
                "api.key_paused": f"this key is paused; activate it at {page}",
                "api.key_expired": f"this key has expired; make one at {page}",
            }.get(
                problem.code,
                "this key is not known here; a key starts with scitex_ and is "
                f"copied whole. Make one at {page}",
            )
            raise ApiProblem(
                401,
                problem.code,
                said,
                headers=problem.headers,
                extra={"link": page},
            ) from problem

    def tools_for(self, caller) -> list:
        hidden = self._hidden(caller)
        return [
            spec
            for spec in super().tools_for(caller)
            if spec.operation.package not in hidden
        ]

    def _dispatch(self, method, params, rpc_id, caller, *rest):
        name = params.get("name")
        called = method == "tools/call" and isinstance(name, str)
        spec = self.specs.get(name) if called else None
        package = spec.operation.package if spec is not None else ""
        if package and package in self._hidden(caller):
            raise RpcError(INVALID_PARAMS, f"Unknown tool: {name}")
        if spec is not None and (missing := _missing_id(spec, params)):
            result = _refused(missing)
        else:
            result = super()._dispatch(method, params, rpc_id, caller, *rest)
        if spec is not None:
            body = result["structuredContent"]
            if package in _outbound.PACKAGES:
                body = _outbound.shown(body)
            if spec.operation.operation_id == _paper_years.OPERATION:
                body = _paper_years.kept(body, params.get("arguments") or {})
            body = _faults.finished(body, package)
            result["structuredContent"] = body
            result["content"] = [
                {"type": "text", "text": json.dumps(body, default=str)}
            ]
        return result


__all__ = ["HubMcp"]


# EOF
