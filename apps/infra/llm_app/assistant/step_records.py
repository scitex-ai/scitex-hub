"""What a step's tag keeps: its outcome and its result or error, cut and scrubbed.

Run12 on dev (2026-12-22): four figure tool calls showed only "failed 34.4 s";
the error text was in no log row (``AssistantStep``), not on the tag, and
after a reload the pane showed no tags at all. Now:

* :func:`step_detail` is the text the tag opens to: the step's result as the
  model read it (an error says why), with secrets masked
  (``errors_app.scrub``) and cut to :data:`STEP_DETAIL_CHARS`. A read's
  successful result is file contents, so it is not kept.
* :func:`clean_tool_steps` checks the tags a saved chat message carries
  (``ChatMessage.tools_used``): a tool name, or ``{name, status,
  duration_ms, image, note, detail}`` with every field bounded.
* :func:`public_tool_steps` is what a shared conversation shows of them:
  names only, never a step's detail.
"""

from __future__ import annotations

from apps.infra.errors_app.scrub import scrub_text
from apps.infra.hub_api.find_tools import FIND
from apps.infra.project_app.services.file_changes import only_reads

#: Characters of a step's result or error kept on its log row and tag.
STEP_DETAIL_CHARS = 2_000
#: Most tags one saved message keeps.
MAX_SAVED_STEPS = 50
_STATUSES = frozenset(
    {"ok", "failed", "timeout", "refused", "needs_confirmation", "skipped", "running"}
)
_TEXT_LIMITS = {"name": 128, "image": 120, "note": 300, "detail": STEP_DETAIL_CHARS}


def step_detail(action, result, status: str) -> str:
    """The text a step's tag opens to ("" = nothing to keep)."""
    if status == "ok" and action is not None:
        if only_reads(action.operation or action.name):
            return ""  # a read's result is the file's contents
    if action is not None and action.name == FIND:
        return ""  # descriptions of tools, for the model
    if result.data.get("shown_to_user") is True:
        return ""  # it is the answer itself (small_tools)
    text = result.for_model(STEP_DETAIL_CHARS)
    detail = scrub_text(text)
    if len(detail) > STEP_DETAIL_CHARS:
        detail = detail[: STEP_DETAIL_CHARS - 1] + "…"
    return detail


def _clean_step(item) -> str | dict | None:
    if isinstance(item, str):
        return item[: _TEXT_LIMITS["name"]] if item else None
    if not isinstance(item, dict) or not isinstance(item.get("name"), str):
        return None
    step = {}
    for key, limit in _TEXT_LIMITS.items():
        value = item.get(key)
        if isinstance(value, str) and value:
            step[key] = value[:limit]
    if not step.get("name"):
        return None
    if item.get("status") in _STATUSES:
        step["status"] = item["status"]
    duration = item.get("duration_ms")
    if isinstance(duration, int) and not isinstance(duration, bool) and duration >= 0:
        step["duration_ms"] = duration
    if "detail" in step:
        step["detail"] = scrub_text(step["detail"])[:STEP_DETAIL_CHARS]
    return step


def clean_tool_steps(value) -> list:
    """A saved message's tags, each a name or a bounded step record."""
    if not isinstance(value, list):
        return []
    steps = (_clean_step(item) for item in value[:MAX_SAVED_STEPS])
    return [step for step in steps if step]


def public_tool_steps(value) -> list[str]:
    """The tags of a shared conversation: tool names only."""
    names = []
    for item in value if isinstance(value, list) else []:
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name:
            names.append(name)
    return names


# EOF
