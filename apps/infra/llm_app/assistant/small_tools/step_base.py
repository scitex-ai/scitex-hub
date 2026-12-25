"""What every step has in common: its project, its links, and how it answers."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from urllib.parse import quote

from django.utils import translation

from .. import grade_gate
from ..actions import ActionContext, ActionResult
from . import kept_back, words


@dataclasses.dataclass(frozen=True)
class _Op:
    """What the grade gate reads of an operation."""

    package: str
    verb: str


def project_root_of(ctx: ActionContext) -> Path | None:
    from apps.infra.project_app.services.file_changes import project_root

    root = project_root(ctx.project)
    return Path(root) if root is not None and Path(root).is_dir() else None


def link_in(ctx: ActionContext):
    """``path -> [path](its page)``: the file as the person can open it."""

    def link(path: str) -> str:
        owner, slug = ctx.project.owner.username, ctx.project.slug
        return (
            f"[{words.plain(path)}](/{quote(owner)}/{quote(slug)}/blob/{quote(path)})"
        )

    return link


def kept_from_ai(ctx: ActionContext, root: Path | None, path: str) -> bool:
    """Whether the AI of this turn may not receive what *path* holds."""
    if root is None or not path:
        return False
    op = _Op("stats", "read")
    return grade_gate.refusal(ctx, op, {"path": path}) is not None


def said(
    ctx: ActionContext, kind: str, answer: str, data: dict, *, alone=False, **more
) -> ActionResult:
    """The step's result, and its answer for the person (*alone*: not for the AI)."""
    shown = kept_back.signed(answer) if alone else answer
    if ctx.small is None and ctx.asked is not None:
        # A large AI words the reply itself, from the answer it may read.
        if alone:
            told = {"ok": data.get("ok", True), "note": kept_back.NOTE}
            return ActionResult(told, for_user=shown, **more)
        return ActionResult({**data, "answer": answer}, **more)
    if ctx.small is not None:
        ctx.small.say(kind, shown)
        ctx.small.kept_back = ctx.small.kept_back or alone
    if alone:
        told = {"ok": data.get("ok", True), "note": kept_back.NOTE}
    else:
        told = {**data, "answer_shown_to_user": answer}
    told["shown_to_user"] = True  # so the step's tag does not repeat it
    return ActionResult(told, **more)


def failed(ctx: ActionContext, kind: str, answer: str, *, alone=False) -> ActionResult:
    return said(ctx, kind, answer, {"ok": False}, alone=alone)


def reads() -> str:
    """The language of the answer in the chat: "ja" or "en"."""
    return "ja" if (translation.get_language() or "").startswith("ja") else "en"


# EOF
