"""The stream events of one app step: ``tool_start``, ``tool_end``, ``open``.

Split out of turn.py (size); turn.py re-exports every name here.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from .actions import ActionContext, ActionResult, AssistantAction, is_safe_open_url
from .step_records import step_detail

#: Most addresses one step's result passes to the pane.
MAX_RETURNED_URLS = 50


def returned_urls(data, found: list | None = None) -> list[str]:
    """Every http(s) or /apps/ address in a step's result, in order, once."""
    found = [] if found is None else found
    if isinstance(data, dict):
        for value in data.values():
            returned_urls(value, found)
    elif isinstance(data, (list, tuple)):
        for value in data:
            returned_urls(value, found)
    elif isinstance(data, str) and (
        data.startswith(("http://", "https://", "/apps/")) and " " not in data
    ):
        if data not in found and len(found) < MAX_RETURNED_URLS:
            found.append(data)
    return found


#: Most sub-steps one step shows, and the longest sub-step label.
MAX_SUBSTEPS = 20
MAX_SUBSTEP_LABEL = 80
SUBSTEP_STATUSES = ("ok", "failed", "skipped", "timeout", "running")
#: Characters of the image label a container tool reports (``tool_end.image``).
MAX_IMAGE_LABEL = 120


#: Where an operation's own body sits in a step result: an app operation's
#: result is ``{"ok", "status", "data": <body>}`` (app_operations.py).
_BODY_KEYS = ("data", "result", "job")


def _raw_steps(data):
    """The ``steps`` list of a result, at its top level or in its body."""
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("steps"), list):
        return data["steps"]
    for key in _BODY_KEYS:
        body = data.get(key)
        if isinstance(body, dict) and isinstance(body.get("steps"), list):
            return body["steps"]
    return None


def substeps(data) -> list[dict]:
    """The ordered ``steps`` a composite operation reported (find, register,
    read, figures, write ...): ``[{label, seconds, status}]``, cleaned. They
    may sit at the result's top level or in its body (``data``)."""
    raw = _raw_steps(data)
    if not isinstance(raw, list):
        return []
    steps = []
    for item in raw[:MAX_SUBSTEPS]:
        if not isinstance(item, dict):
            continue
        label = " ".join(str(item.get("label") or "").split())[:MAX_SUBSTEP_LABEL]
        if not label:
            continue
        step = {"label": label}
        seconds = item.get("seconds")
        if isinstance(seconds, (int, float)) and not isinstance(seconds, bool):
            step["seconds"] = round(max(0.0, float(seconds)), 1)
        status = str(item.get("status") or "")
        if status in SUBSTEP_STATUSES:
            step["status"] = status
        steps.append(step)
    return steps


def step_title(data) -> str:
    """What the step made, in its own words ("The year 2026 in review"), when an
    operation that makes several things says so: ``step_title`` at the result's
    top level or in its body (``data``). It takes the operation's title's place
    on the tag."""
    if not isinstance(data, dict):
        return ""
    bodies = [data, *(data.get(key) for key in _BODY_KEYS)]
    for body in bodies:
        title = body.get("step_title") if isinstance(body, dict) else None
        if isinstance(title, str) and title.strip():
            return " ".join(title.split())[:MAX_SUBSTEP_LABEL]
    return ""


def _start_event(label: str, action: AssistantAction | None) -> dict:
    """``tool_start``: the short title, and the full summary for the tag's hover."""
    start = {"type": "tool_start", "name": label}
    if action is not None and action.summary and action.summary != label:
        start["summary"] = action.summary
    return start


def _step_events(
    label: str,
    result: ActionResult,
    status: str,
    elapsed: int,
    action: AssistantAction | None = None,
    ctx: ActionContext | None = None,
):
    """``tool_end`` (plus ``open``). A completed app operation also names its
    package, operation id and project, so the pane can tell the app page
    beside it to refresh (``scitex:assistant-step-done``, stream-handler.ts)."""
    end = {"type": "tool_end", "name": label, "status": status, "duration_ms": elapsed}
    # A step still running: the pane shows this sentence, in the user's
    # language, in place of its status (step_runner.still_running).
    # So does a call that did not run because the model was cut off in it.
    if status in ("running", "refused") and isinstance(result.data.get("note"), str):
        end["note"] = result.data["note"]
    title = step_title(result.data)
    if title:
        end["title"] = title
    # The image a container tool ran on, "<id> (pinned)": shown on the tag.
    image = result.data.get("image")
    if isinstance(image, str) and image:
        end["image"] = image[:MAX_IMAGE_LABEL]
    # The result or error the tag opens to (step_records.step_detail); kept
    # with the saved message so it opens after a reload too.
    if status != "running":
        detail = step_detail(action, result, status)
        if detail:
            end["detail"] = detail
    if result.link_url and is_safe_open_url(result.link_url):
        end["url"] = result.link_url
    # The addresses the step really returned: the only foreign links the
    # answer may carry (a model once invented "https://your-domain.com/...").
    found = returned_urls(result.data)
    if found:
        end["urls"] = found
    # A composite operation's own sub-steps, shown under the step's tag.
    steps = substeps(result.data)
    if steps:
        end["steps"] = steps
    if status == "ok" and action is not None and action.operation:
        end["package"] = action.package
        end["operation"] = action.operation
        end["project"] = ctx.project_ref if ctx is not None else ""
    yield end
    if result.pictures and ctx is not None and ctx.project is not None:
        owner = ctx.project.owner.username
        yield {"type": "context", "username": owner, "slug": ctx.project.slug}
        media = [
            {"type": "image", "path": path, "ext": PurePosixPath(path).suffix}
            for path in result.pictures
        ]
        yield {"type": "tool_result", "media": media}
    if result.open_url and is_safe_open_url(result.open_url):
        yield {
            "type": "open",
            "url": result.open_url,
            "label": result.open_label or title or label,
        }


# EOF
