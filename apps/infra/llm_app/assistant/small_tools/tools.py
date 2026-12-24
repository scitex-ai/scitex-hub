"""The four steps a small model may ask for, each done as a whole by the server.

* ``compare_table``: test, figure, results file, registered numbers
  (scitex-stats and FigRecipe in one recorded run, :mod:`.recorded_run`);
* ``paper_results``: a paragraph of exactly these numbers in the paper
  (scitex-writer, :mod:`.paper`), or taking it out again;
* ``paper_pdf``: the PDF, shown to the person;
* ``number_origin``: where a number comes from (scitex-clew, :mod:`.origin`).

Each step writes its own answer for the person (:mod:`.words`): the numbers in
it are the ones just calculated or registered. A step that could not be done
says so in the same way, and what the person can do next.

None of them needs the AI to read the person's files, so an AI that may not
receive them can still ask for the step: the answer then goes to the person
alone (:mod:`.kept_back`).
"""

from __future__ import annotations

import dataclasses
import logging
from pathlib import Path
from urllib.parse import quote, urlencode

from django.utils.translation import gettext_noop

from .. import grade_gate
from ..actions import ActionContext, ActionResult, AssistantAction
from . import kept_back, origin, paper, recorded_run, request, words
from .english import word_for
from .results_paragraph import NotRegistered, WordsMissing, names_in

logger = logging.getLogger(__name__)

APP = "SciTeX"
SCRIPT = "compare_groups.py"
MARK = "SCITEX_COMPARE_RESULT "


@dataclasses.dataclass(frozen=True)
class _Op:
    """What the grade gate reads of an operation."""

    package: str
    verb: str


def _root(ctx: ActionContext) -> Path | None:
    from apps.infra.project_app.services.file_changes import project_root

    root = project_root(ctx.project)
    return Path(root) if root is not None and Path(root).is_dir() else None


def _link(ctx: ActionContext):
    """``path -> [path](its page)``: the file as the person can open it."""

    def link(path: str) -> str:
        owner, slug = ctx.project.owner.username, ctx.project.slug
        return (
            f"[{words.plain(path)}](/{quote(owner)}/{quote(slug)}/blob/{quote(path)})"
        )

    return link


def _kept_back(ctx: ActionContext, root: Path | None, path: str) -> bool:
    """Whether the AI of this turn may not receive what *path* holds."""
    if root is None or not path:
        return False
    op = _Op("stats", "read")
    return grade_gate.refusal(ctx, op, {"path": path}) is not None


def _said(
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


def _failed(ctx: ActionContext, kind: str, answer: str, *, alone=False) -> ActionResult:
    return _said(ctx, kind, answer, {"ok": False}, alone=alone)


# ------------------------------------------------------------------ compare


def _compare(ctx: ActionContext, root: Path, arguments: dict) -> tuple[str, dict]:
    """Run the comparison: the table's path, and what the run reports."""
    turn = ctx.small or ctx.asked or request.SmallTurn()
    table, choices = turn.table(root, str(arguments.get("table") or ""))
    if not table:
        return "", {"ok": False, "reason": "table", "tables": choices}
    store = recorded_run.project_store(ctx)
    given = ["--table", table]
    for name in ("group", "value"):
        chosen = arguments.get(f"{name}_column")
        # Only a column the person named: the AI has not seen the table.
        if isinstance(chosen, str) and chosen.strip() and chosen in turn.message:
            given.append(f"--{name}={chosen.strip()}")
    if request.says_same_people(turn.message):  # changes the test: his words only
        given.append("--paired")
    if store is not None:
        try:
            workspace = paper.workspace_of(root)
            given += ["--workspace", str(workspace.relative_to(root))]
        except paper.CannotWrite:
            pass  # calculated all the same; the answer says it is not registered
    done = recorded_run.run(root, SCRIPT, given, store, mark=MARK)
    if done.get("reason") == "no_column":
        # The model named a column the table does not have: found from the table.
        kept = [a for a in given if not a.startswith(("--group=", "--value="))]
        done = recorded_run.run(root, SCRIPT, kept, store, mark=MARK)
    return table, done


def compare_table(ctx: ActionContext, arguments: dict) -> ActionResult:
    kind = request.COMPARE
    root = _root(ctx)
    if root is None:
        return _failed(ctx, kind, words.no_table([]))
    try:
        table, done = _compare(ctx, root, arguments)
    except (recorded_run.RunFailed, paper.CannotWrite, OSError):
        logger.exception("comparison failed in project %s", ctx.project_ref)
        return _failed(ctx, kind, words.failed_step())
    if done.get("reason") == "table":
        return _failed(ctx, kind, words.no_table(done["tables"]))
    alone = _kept_back(ctx, root, table)
    if not done.get("ok"):
        return _failed(ctx, kind, words.cannot_compare(done, table), alone=alone)
    return _said(
        ctx,
        kind,
        words.compared(done, _link(ctx)),
        {"ok": True, **{k: done[k] for k in ("name", "results", "figure", "run")}},
        alone=alone,
        pictures=(done["figure"],),
    )


# -------------------------------------------------------------------- paper


def paper_results(ctx: ActionContext, arguments: dict) -> ActionResult:
    kind = request.WRITE
    root = _root(ctx)
    if root is None:
        return _failed(ctx, kind, words.cannot_write("number"))
    turn = ctx.small or ctx.asked or request.SmallTurn()
    try:
        if request.asks_to_remove(turn.message):
            return _said(
                ctx, kind, words.removed(paper.remove_results(root)), {"ok": True}
            )
        own = " ".join(str(arguments.get("own_sentence") or "").split())
        if own and own in " ".join(turn.message.split()):
            done = paper.write_given(root, own, turn.message)
            return _said(ctx, kind, words.written_given(done, _link(ctx)), {"ok": True})
        made = paper.comparisons(root)
        if not made and turn.table(root)[0]:
            # Asked for the results before anything was compared: both are done.
            result = compare_table(ctx, {})
            if not result.ok:
                return result
            made = paper.comparisons(root)
        if not made:
            return _failed(ctx, kind, words.no_table(turn.table(root)[1]))
        store = recorded_run.project_store(ctx)
        given = _words(arguments, made[0]["result"], turn.message)
        done = paper.write_results(root, store, made[0], given)
    except (NotRegistered, WordsMissing):
        return _failed(ctx, kind, words.cannot_write("not_registered"))
    except paper.CannotWrite as exc:
        return _failed(ctx, kind, words.cannot_write(str(exc)))
    except OSError:
        logger.exception("the paper of %s was not written", ctx.project_ref)
        return _failed(ctx, kind, words.failed_step())
    numbers = request.numbers_in(turn.message)
    return _said(
        ctx,
        kind,
        words.written(done, _link(ctx), numbers),
        {"ok": True, "file": done["file"]},
        alone=_kept_back(ctx, root, made[0]["result"].get("table") or ""),
    )


def _words(arguments: dict, result: dict, message: str) -> dict:
    """An English word for every name of the result that needs one.

    The model's, when it was given the names; else a common word this module
    knows, else "group 1". The person reads which word stands for which name.
    """
    given = arguments.get("english_words")
    pairs = {}
    for item in given if isinstance(given, list) else []:
        if isinstance(item, dict):
            pairs[str(item.get("name") or "")] = str(item.get("english") or "")
    groups = [g["name"] for g in result["groups"]]
    for name in names_in(result):
        if name.isascii():
            continue
        spare = f"group {groups.index(name) + 1}" if name in groups else "measured value"
        pairs[name] = word_for(name, pairs.get(name, ""), message) or spare
    return pairs


def paper_pdf(ctx: ActionContext, arguments: dict) -> ActionResult:
    from apps.infra.project_app.services.writer_workspace_layout import (
        get_compiled_pdf_path,
    )
    from apps.workspace.writer_app.assistant_actions import compile_pdf

    kind = request.PDF
    root = _root(ctx)
    if root is None:
        return _failed(ctx, kind, words.pdf_failed(""))
    try:
        paper.workspace_of(root)
    except (paper.CannotWrite, OSError):
        logger.exception("no paper in %s", ctx.project_ref)
        return _failed(ctx, kind, words.pdf_failed(""))
    made = compile_pdf(ctx, {})
    if made.data.get("status") == "still running":
        return _failed(ctx, kind, words.pdf_running())
    if not made.ok:
        return _failed(ctx, kind, words.pdf_failed(str(made.data.get("error") or "")))
    pdf = Path(get_compiled_pdf_path(root))
    shown = pdf.relative_to(root).as_posix()
    return _said(
        ctx,
        kind,
        words.pdf_ready(_link(ctx)(shown), _pages(pdf)),
        {"ok": True, "pdf": shown},
        open_url=f"/apps/live-paper/?{urlencode({'project': ctx.project_ref})}",
        open_label="Live Paper",
    )


def _pages(pdf: Path) -> int | None:
    try:
        from pypdf import PdfReader

        return len(PdfReader(str(pdf)).pages)
    except Exception:  # noqa: BLE001 - the count is a courtesy
        return None


# ------------------------------------------------------------------- origin


def number_origin(ctx: ActionContext, arguments: dict) -> ActionResult:
    kind = request.ORIGIN
    root = _root(ctx)
    turn = ctx.small or ctx.asked or request.SmallTurn()
    asked = request.numbers_in(str(arguments.get("number") or ""))
    said = request.numbers_in(turn.message)
    # The number the person wrote; the model's own reading only if he wrote it.
    number = next((n for n in asked if n in said), "") or next(iter(said or asked), "")
    if not number or root is None:
        answer = origin.not_known()
    else:
        answer = origin.ask_clew(root, recorded_run.project_store(ctx), number)
    return _said(
        ctx,
        kind,
        words.origin_of(number or "?", answer, str(root or "")),
        {"ok": True, "known": answer["known"]},
        alone=answer["known"] and _kept_back(ctx, root, _source_of(answer)),
    )


def _source_of(answer: dict) -> str:
    """The first file of the answer; the paper itself when it names none."""
    for match in answer["matches"]:
        source = match.get("source") if isinstance(match, dict) else None
        if isinstance(source, dict) and source.get("file"):
            return str(source["file"])
    return ".scitex/writer/" + paper.SECTION


# -------------------------------------------------------------- definitions


def _object(**properties) -> dict:
    return {"type": "object", "properties": properties, "required": []}


_TEXT = {"type": "string"}

ACTIONS = {
    request.COMPARE: AssistantAction(
        name="compare_table",
        app=APP,
        title=gettext_noop("Compare the groups of a table"),
        description=(
            "Compares the groups of a CSV or Excel table of the project: chooses "
            "the test, calculates, draws the figure, saves both. Leave out what "
            "the user did not say; the table and columns are then found."
        ),
        parameters=_object(
            table={**_TEXT, "description": "file name, if the user named one"},
            group_column=_TEXT,
            value_column=_TEXT,
        ),
        run=compare_table,
        needs_edit=True,
        package="stats",
        timeout_seconds=200,
    ),
    request.WRITE: AssistantAction(
        name="paper_results",
        app=APP,
        title=gettext_noop("Write the results into the paper"),
        description=(
            "Writes the calculated results and the figure into the paper. The "
            "server writes the text and the numbers. Also takes it out again."
        ),
        parameters=_object(
            english_words={
                "type": "array",
                "description": "English word for each name that is not English",
                "items": _object(name=_TEXT, english=_TEXT),
            },
            own_sentence={
                **_TEXT,
                "description": "only an English sentence copied from the user",
            },
        ),
        run=paper_results,
        needs_edit=True,
        package="writer",
        timeout_seconds=200,
    ),
    request.PDF: AssistantAction(
        name="paper_pdf",
        app=APP,
        title=gettext_noop("Make the PDF of the paper"),
        description="Makes the PDF of the paper and opens it for the user.",
        run=paper_pdf,
        needs_edit=True,
        package="writer",
        timeout_seconds=300,
    ),
    request.ORIGIN: AssistantAction(
        name="number_origin",
        app=APP,
        title=gettext_noop("Look up where a number comes from"),
        description="Says where a number comes from: file, script, and its check.",
        parameters=_object(number=_TEXT),
        run=number_origin,
        package="clew",
    ),
}


def with_names(action: AssistantAction, ctx: ActionContext) -> AssistantAction:
    """``paper_results`` told which names need a word, if the AI may know them."""
    root = _root(ctx) if action.name == "paper_results" else None
    made = paper.comparisons(root) if root is not None else []
    if not made or _kept_back(ctx, root, made[0]["result"].get("table") or ""):
        return action
    names = [n for n in names_in(made[0]["result"]) if not n.isascii()]
    if not names:
        return action
    said = f"{action.description} Give english_words for: {', '.join(names[:8])}."
    return dataclasses.replace(action, description=said)


# EOF
