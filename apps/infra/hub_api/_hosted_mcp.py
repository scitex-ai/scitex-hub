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

from scitex_sdk.app._api_mcp_hosted._wire import INVALID_PARAMS, RpcError
from scitex_sdk.app.api_mcp_http import HostedMcp

from . import _faults, _outbound


class HubMcp(HostedMcp):
    """:class:`HostedMcp` without the tools hidden from the caller."""

    def _hidden(self, caller) -> frozenset:
        from apps.workspace.apps_app.services.app_audience import hidden_api_packages

        packages = {spec.operation.package for spec in self.specs.values()}
        return hidden_api_packages(packages, caller.user)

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
        result = super()._dispatch(method, params, rpc_id, caller, *rest)
        if spec is not None:
            body = result["structuredContent"]
            if package in _outbound.PACKAGES:
                body = _outbound.shown(body)
            body = _faults.finished(body, package)
            result["structuredContent"] = body
            result["content"] = [
                {"type": "text", "text": json.dumps(body, default=str)}
            ]
        return result


__all__ = ["HubMcp"]


# EOF
