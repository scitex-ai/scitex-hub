"""A small text file is read when the AI opens it.

``hub.files.get`` answers with a file's path, size and a signed address. The
model does not follow addresses, so for ``data/monthly.csv`` it got nothing to
work with, and once asked the user to "open a web page on the internet" for our
own ``/signed/files/...`` (dev, 2026-12-24).

For the pane the answer therefore holds the text itself, and no address. The
Hub's operations are not checked by ``grade_gate``, because they returned no
contents; here they do, so the file's grade is checked first, for the path as
asked and for the file it leads to.
"""

from __future__ import annotations

import dataclasses
from functools import partial
from pathlib import Path

from django.utils import translation

from apps.infra.project_app.services import grades
from apps.infra.project_app.services.filesystem.permissions import (
    resolve_repository_path,
)

from .actions import ActionContext, ActionResult, AssistantAction

OPENS_FILE = "hub.files.get"
#: What one answer may hold, in bytes; a longer file is not cut but named.
MAX_BYTES = 12_000
#: Room for that text and the file's own facts in what the model reads.
RESULT_CHARS = 16_000

_ADDRESS = ("download_url", "download_expires_at")


def _note(root: Path | None, relative: str, ctx) -> dict:
    """``content``, or ``content_note`` that says why there is none."""
    target = resolve_repository_path(root, relative) if root is not None else None
    if target is None or not Path(target).is_file():
        return {"content_note": "This file cannot be read here."}
    target = Path(target).resolve()
    for asked in dict.fromkeys((relative, target.relative_to(root).as_posix())):
        refused = grades.check(root, asked, ctx.clearance, ctx.destination)
        if refused:
            return {"content_note": refused.message(translation.get_language())}
    size = target.stat().st_size
    if size > MAX_BYTES:
        return {
            "content_note": f"The file has {size} bytes; only files of up to "
            f"{MAX_BYTES} bytes are given as text. Read it with a tool that takes "
            "its path."
        }
    data = target.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        return {"content_note": "This is not a text file."}
    return {"content": text}


def with_contents(result: ActionResult, root: Path | None, ctx) -> ActionResult:
    """*result* of ``hub.files.get`` as the model gets it."""
    data = result.data.get("data") if isinstance(result.data, dict) else None
    if not isinstance(data, dict) or not result.data.get("ok"):
        return result
    path = data.get("path")
    facts = {k: v for k, v in data.items() if k not in _ADDRESS}
    if data.get("download_url") and isinstance(path, str):
        facts.update(_note(root, path, ctx))
    told = {**result.data, "data": facts}
    if note := facts.get("content_note"):
        # Not "opened": the step did not give what it is for (2026-12-24, a file
        # shown as opened whose text the AI never got).
        told.update(ok=False, error=note)
    return dataclasses.replace(result, data=told, result_chars=RESULT_CHARS)


def _run(run, ctx: ActionContext, arguments: dict) -> ActionResult:
    from .grade_gate import project_folder

    return with_contents(run(ctx, arguments), project_folder(ctx.project), ctx)


def reading(action: AssistantAction) -> AssistantAction:
    """*action*, and when it opens a file, with the file's text in its answer."""
    if action.operation != OPENS_FILE:
        return action
    return dataclasses.replace(action, run=partial(_run, action.run))


# EOF
