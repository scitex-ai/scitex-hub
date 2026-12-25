"""Whether a tool call may run: only a whole one, with every required argument.

Measured on our own Qwen server (vLLM), 2026-12-23: a call that was cut off at the
output limit comes back as valid JSON with the unfinished argument left out
(``save_text`` asked for with a file and a text: ``{"file": "story.txt"}``), or,
streamed, as the arguments so far. The arguments alone therefore do not show it:

* from an answer that was cut off, no call runs, whatever it looks like;
* a call without an argument its tool requires does not run either, and is not put
  before the user to confirm. An app operation's own endpoint refuses it too, but
  only once it runs; the browser's and the Workspace's tools were not checked here.

One rule for the pane (turn.py) and for a user's own key (services/mcp_tool_loop*).
"""

from __future__ import annotations

import json

#: What the model reads for a call of an answer that was cut off.
CUT_CALL_ERROR = (
    "Not run: your answer was cut off, so this call may be incomplete. Call the "
    "tool again with shorter arguments, or in smaller parts."
)
NOT_AN_OBJECT = "Arguments must be an object."


def whole_arguments(raw: object) -> dict | None:
    """The arguments of a tool call ({} when it has none), or None when they are
    not a whole object."""
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def read_call(call: dict, parameters: dict | None, *, cut: bool) -> tuple:
    """``(arguments, "")`` of a call that may run, else ``(None, why not)``.

    *parameters* is the tool's schema (None: the tool is not known here), *cut*
    says that the answer ended before the model was done.
    """
    if cut:
        return None, CUT_CALL_ERROR
    arguments = whole_arguments((call.get("function") or {}).get("arguments"))
    if arguments is None:
        return None, NOT_AN_OBJECT
    required = (parameters or {}).get("required") or []
    missing = [name for name in required if name not in arguments]
    if missing:
        return None, f"Not run: missing required argument(s): {', '.join(missing)}."
    return arguments, ""


def parameters_of(tools: list[dict]) -> dict[str, dict]:
    """The schema of each offered tool, by its name."""
    functions = [tool.get("function") or {} for tool in tools or []]
    return {f.get("name", ""): f.get("parameters") or {} for f in functions}


def sendable(calls: list[dict]) -> list[dict]:
    """*calls* as they go back to the provider: several refuse a request whose
    earlier arguments are not a JSON object."""
    kept = []
    for call in calls:
        function = call.get("function") or {}
        if whole_arguments(function.get("arguments")) is None:
            call = {**call, "function": {**function, "arguments": "{}"}}
        kept.append(call)
    return kept


# EOF
