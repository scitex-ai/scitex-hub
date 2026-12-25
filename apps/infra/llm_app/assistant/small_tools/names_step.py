"""The step for the person's own names and the language of his paper.

It keeps them for the project (:mod:`.shown_names`). A figure and a paragraph
that are there already follow at once; what the same message asks for besides is
done by its own step, after this one.
"""

from __future__ import annotations

import logging
from pathlib import Path

from ..actions import ActionContext, ActionResult
from . import paper, recorded_run, request, results_work, shown_names, words
from .results_paragraph import NotRegistered, WordsMissing, names_in
from .step_base import failed, kept_from_ai, link_in, project_root_of, said

logger = logging.getLogger(__name__)


def _wish(root: Path, turn, arguments: dict) -> shown_names.Wish:
    """What the message says; of the AI only names the project knows."""
    if turn.wish:
        return turn.wish
    known = shown_names.known(root)
    wish = shown_names.read(turn.message, known)
    wish.language = shown_names.language_in(turn.message)
    if not wish.language and arguments.get("language") in ("ja", "en"):
        wish.language = arguments["language"]
    there = {name.lower(): name for name in known}
    given = arguments.get("names")
    for item in given if isinstance(given, list) else []:
        if not isinstance(item, dict):
            continue
        name = there.get(str(item.get("name") or "").strip().lower())
        to = " ".join(str(item.get("shown") or "").split())
        if name and to and name not in wish.names:
            shown_names.keep(wish, name, to)
    return wish


def use_names(ctx: ActionContext, arguments: dict) -> ActionResult:
    kind = request.NAMES
    root = project_root_of(ctx)
    turn = ctx.small or ctx.asked or request.SmallTurn()
    if root is None:
        return failed(ctx, kind, words.no_names([]))
    wish = _wish(root, turn, arguments)
    tables = request.tables_in(root)
    alone = bool(tables) and kept_from_ai(ctx, root, tables[0])
    if not wish.names and not wish.language:
        return failed(ctx, kind, words.no_names(wish.refused), alone=alone)
    if wish.language == shown_names.JA and not paper.can_be_japanese():
        return failed(ctx, kind, words.no_japanese(), alone=alone)
    made = paper.comparisons(root)[:1]
    figure, unfinished, written = "", False, None
    try:
        shown_names.store(root, wish)
        if made and request.COMPARE not in turn.kinds:
            if set(wish.names) & set(names_in(made[0]["result"])):
                again = results_work.draw_again(
                    ctx, root, made[0]["result"], turn.message
                )
                figure, unfinished = again.get("figure") or "", not again.get("ok")
        if request.WRITE not in turn.kinds and _is_written(root, made):
            written = results_work.write(ctx, root, made[0], arguments, turn.message)
            written["asked_language"] = wish.language
    except (recorded_run.RunFailed, OSError):
        logger.exception("names of %s: a part was not done", ctx.project_ref)
        unfinished = True
    except (NotRegistered, WordsMissing):
        return failed(ctx, kind, words.cannot_write("not_registered"), alone=alone)
    except paper.CannotWrite as exc:
        return failed(ctx, kind, words.cannot_write(str(exc)), alone=alone)
    link = link_in(ctx)
    others = _without_a_name(root, made, wish)
    parts = [words.renamed(wish, link(figure) if figure else "", unfinished, others)]
    if written is not None:
        parts.append(words.written(written, link))
    elif not parts[0]:
        parts.append(words.language_kept(wish.language))
    return said(
        ctx,
        kind,
        "\n\n".join(p for p in parts if p),
        {"ok": True, "file": shown_names.FILE},
        alone=alone,
        **({"pictures": (figure,)} if figure else {}),
    )


def _without_a_name(root: Path, made: list[dict], wish) -> list[str]:
    """The other groups, when he named one: a paper with one name in his language
    and one from the table looks unfinished."""
    groups = [g["name"] for g in made[0]["result"]["groups"]] if made else []
    if not set(groups) & set(wish.names):
        return []
    kept = shown_names.load(root)
    return [g for g in groups if not kept["names"].get(g)]


def _is_written(root: Path, made: list[dict]) -> bool:
    return bool(made) and paper.stands(root, made[0]["name"])


# EOF
