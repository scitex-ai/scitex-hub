"""Expose an opted-in app's project API to the signed-in Hub assistant."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.http import QueryDict
from scitex_sdk.app.api_mcp import tool_specs
from scitex_sdk.app.api_serve import admitted_plugins, operation_of, operation_view

from apps.infra.hub_api._faults import told


@dataclass
class ProjectApiTools:
    request: Any
    entries: dict
    project: str | None

    def definitions(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": self.parameters(spec.input_schema),
                },
            }
            for spec, _view in self.entries.values()
        ]

    def parameters(self, schema: dict) -> dict:
        if not self.project:
            return schema
        return {
            **schema,
            "properties": {
                name: value
                for name, value in schema["properties"].items()
                if name != "project"
            },
            "required": [name for name in schema["required"] if name != "project"],
        }

    def only_reads(self, name: str) -> bool:
        """Whether the tool *name* leaves everything as it was."""
        return self.entries[name][0].operation.access == "read"

    def execute(self, name: str, arguments: dict) -> str:
        """Run the SDK's ordinary REST view with the originating chat identity."""
        if not isinstance(arguments, dict):
            return json.dumps({"error": "Tool arguments must be an object"})
        spec, view = self.entries[name]
        operation = spec.operation
        request = copy.copy(self.request)
        request.META = self.request.META.copy()
        request.method = operation.method
        params = dict(arguments)
        if self.project:
            params["project"] = self.project
        identifiers = {}
        if operation.id_param:
            item = params.pop(operation.id_param, None)
            if not isinstance(item, str) or not item or len(item) > 255:
                return json.dumps({"error": f"{operation.id_param} is required"})
            identifiers[operation.id_param] = item
        request.GET = QueryDict(mutable=True)
        if request.method == "GET":
            request.GET.update(params)
        else:
            request._body = json.dumps(params, sort_keys=True).encode()
            chat_key = self.request.headers.get("Idempotency-Key", "")
            if chat_key:
                payload = repr((chat_key, name, identifiers)).encode() + request._body
                request.META["HTTP_IDEMPOTENCY_KEY"] = hashlib.sha256(
                    payload
                ).hexdigest()
                request.__dict__.pop("headers", None)
        answer = view(request, **identifiers)
        return answer.content.decode("utf-8")


def project_api_tools(request, app_name: str) -> ProjectApiTools | None:
    """Discover tools only for an app explicitly enabled by this deployment."""
    if request is None or app_name not in settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES:
        return None
    entries = {}
    for ref, plugin in admitted_plugins():
        if ref.name != app_name:
            continue
        routes = {
            operation_of(plugin, route).operation_id: route for route in plugin.routes
        }
        for spec in tool_specs(plugin):
            op = spec.operation
            if op.project_scoped:
                view = operation_view(plugin, routes[op.operation_id])
                entries[spec.name] = spec, told(view, plugin.id)
    if not entries:
        return None
    from apps.infra.llm_app.views.chat_prompt import request_context

    context = request_context(json.loads(request.body))
    page = context.get("page")
    selected = None
    if isinstance(page, str) and page.startswith(f"/apps/{app_name}/"):
        try:
            (selected,) = parse_qs(urlsplit(page).query).get("project", ())
        except ValueError:
            pass
    return ProjectApiTools(request, entries, selected)
