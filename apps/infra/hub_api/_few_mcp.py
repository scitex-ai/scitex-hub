"""The hosted MCP endpoint with few tools: ``/api/v1/mcp/few``.

A key for everything lists 130 tools at ``/api/v1/mcp``, about 58,000 tokens
(dev, 2026-12-24), and an AI client loads them all before the first question.
The protocol offers nothing against that: its pages are read to the end by the
client, and a list that changes needs a stream this stateless server does not
open. So this endpoint lists the few tools everybody needs, ``find_tools`` and
what runs a found tool; the whole list stays at ``/api/v1/mcp``.

What runs a found tool is two tools, because a client asks its user by the
annotations of the tool it calls: reading may be allowed for good and changing
each time. ``use_reading_tool`` refuses a tool that changes something.

Every call runs exactly as at the whole endpoint, with the same scopes, limits
and prices; the search only knows the tools the caller's key may use.
"""

from __future__ import annotations

import json

from . import find_tools as search
from ._hosted_mcp import HubMcp
from .tool_facts import PLAIN, of_operation

#: Listed beside the search, in this order, where the key allows them.
AT_HAND = (
    "hub_projects_list",
    "hub_projects_create",
    "hub_files_list",
    "hub_files_get",
    "hub_files_create",
    "hub_files_update",
)
INSTRUCTIONS = (
    "SciTeX: projects, files, statistics, figures, literature, datasets, papers "
    "and the source of every number in them. Only a few tools are listed. For "
    f"anything else call {search.FIND} with what you want to do, then run a found "
    f"tool with {search.USE_READING} (it changes nothing) or {search.USE}."
)


def _tool(name: str, title: str, text: str, schema: dict, *, reads: bool) -> dict:
    return {
        "name": name,
        "title": title,
        "description": text,
        "inputSchema": schema,
        "annotations": {"readOnlyHint": reads, "destructiveHint": not reads},
    }


FIND = _tool(
    search.FIND,
    "Find a tool",
    "Finds the tools for what you want to do: statistics, figures, literature, "
    "datasets, the numbers of a paper and their source, reviews, running code, the "
    "web, your account. Answers the best 3 to 8 with their arguments.",
    search.WANT,
    reads=True,
)
USE_READING = _tool(
    search.USE_READING,
    "Use a tool that only reads or calculates",
    f"Runs a tool that {search.FIND} found and that needs only the right to read.",
    search.CALL,
    reads=True,
)
USE = _tool(
    search.USE,
    "Use a tool that may change something",
    f"Runs any tool that {search.FIND} found: also one that creates, changes, "
    "deletes, publishes or costs something.",
    search.CALL,
    reads=False,
)


class FewMcp(HubMcp):
    """:class:`HubMcp` that lists a few tools and finds the others."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, instructions=INSTRUCTIONS, **kwargs)

    def _described(self, spec, caller) -> search.Tool:
        reads = spec.operation.access == "read"
        return search.Tool(
            name=spec.name,
            title=spec.title,
            description=spec.description,
            parameters=self.tool_json(spec, caller)["inputSchema"],
            facts=of_operation(spec.operation),
            plain=PLAIN.get(spec.operation.operation_id, ""),
            run_with=search.USE_READING if reads else search.USE,
            at_hand=spec.name in AT_HAND,
        )

    def _listed(self, caller) -> list[dict]:
        allowed = {spec.name: spec for spec in self.tools_for(caller)}
        at_hand = [
            self.tool_json(allowed[name], caller) for name in AT_HAND if name in allowed
        ]
        writes = any(s.operation.access == "write" for s in allowed.values())
        return [*at_hand, FIND, USE_READING, *([USE] if writes else [])]

    def _found(self, caller, arguments) -> dict:
        want = arguments.get("want") if isinstance(arguments, dict) else None
        tools = [self._described(spec, caller) for spec in self.tools_for(caller)]
        said = search.answer(
            want if isinstance(want, str) else "",
            tools,
            use="Call the tool named in `run_with`, with the name and the arguments.",
        )
        return _result(said)

    def _dispatch(self, method, params, rpc_id, caller, *rest):
        if method == "tools/list":
            return {"tools": self._listed(caller)}
        if method != "tools/call":
            return super()._dispatch(method, params, rpc_id, caller, *rest)
        name = params.get("name")
        if name == search.FIND:
            return self._found(caller, params.get("arguments"))
        if name in (search.USE, search.USE_READING):
            real, arguments = search.meant(name, params.get("arguments"))
            if real == name:
                return _refused("Give the `name` of the tool to run.")
            spec = self.specs.get(real)
            if (
                name == search.USE_READING
                and spec is not None
                and spec.operation.access != "read"
            ):
                return _refused(
                    f"{real} may change something or cost something: call it with "
                    f"{search.USE}."
                )
            params = {**params, "name": real, "arguments": arguments}
        return super()._dispatch(method, params, rpc_id, caller, *rest)


def _result(body: dict) -> dict:
    return {
        "content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False)}],
        "structuredContent": body,
        "isError": body.get("ok") is False,
    }


def _refused(why: str) -> dict:
    return _result({"ok": False, "error": why})


__all__ = ["FewMcp"]


# EOF
