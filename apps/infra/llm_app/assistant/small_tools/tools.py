"""The steps a small model may ask for, each done as a whole by the server.

* ``compare_table``: test, figure, results file, registered numbers
  (scitex-stats and FigRecipe in one recorded run, :mod:`.recorded_run`);
* ``paper_results``: a paragraph of exactly these numbers in the paper
  (scitex-writer, :mod:`.paper`), or taking it out again;
* ``shown_names``: the person's own names for columns and groups, and the
  language of the paper (:mod:`.names_step`);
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
from urllib.parse import urlencode

from django.utils.translation import gettext_noop

from ..actions import ActionContext, ActionResult, AssistantAction
from . import (
    front_matter,
    front_words,
    origin,
    origin_words,
    paper,
    questions,
    recorded_run,
    request,
    result_words,
    results_work,
    shown_names,
    words,
)
from .names_step import use_names
from .results_paragraph import NotRegistered, WordsMissing, names_in
from .step_base import failed as _failed
from .step_base import kept_from_ai as _kept_back
from .step_base import link_in as _link
from .step_base import project_root_of as _root
from .step_base import reads
from .step_base import said as _said

logger = logging.getLogger(__name__)

APP = "SciTeX"


# ------------------------------------------------------------------ compare


def compare_table(ctx: ActionContext, arguments: dict) -> ActionResult:
    kind = request.COMPARE
    root = _root(ctx)
    if root is None:
        return _failed(ctx, kind, words.no_table([]))
    try:
        table, done = results_work.compare(ctx, root, arguments)
    except (recorded_run.RunFailed, paper.CannotWrite, OSError):
        logger.exception("comparison failed in project %s", ctx.project_ref)
        return _failed(ctx, kind, words.failed_step())
    if done.get("reason") == "table":
        return _failed(ctx, kind, words.no_table(done["tables"]))
    alone = _kept_back(ctx, root, table)
    if not done.get("ok"):
        return _failed(ctx, kind, words.cannot_compare(done, table), alone=alone)
    named = shown_names.with_shown(shown_names.load(root), done["result"], reads())
    return _said(
        ctx,
        kind,
        words.compared(
            {**done, "result": named}, _link(ctx), result_words.rows_used(named)
        ),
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
        if language := shown_names.language_in(turn.message):
            shown_names.store(root, shown_names.Wish(language=language))
        done = results_work.write(ctx, root, made[0], arguments, turn.message)
        done["asked_language"] = language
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


def paper_back(ctx: ActionContext, arguments: dict) -> ActionResult:
    """Undo the last change of the paragraphs written here."""
    kind = request.BACK
    root = _root(ctx)
    if root is None:
        return _failed(ctx, kind, words.nothing_to_undo())
    try:
        done = paper.put_back(root, recorded_run.project_store(ctx))
    except paper.CannotWrite as exc:
        return _failed(ctx, kind, words.cannot_write(str(exc)))
    except OSError:
        logger.exception("the paper of %s was not put back", ctx.project_ref)
        return _failed(ctx, kind, words.nothing_to_undo())
    if done is None:
        return _failed(ctx, kind, words.nothing_to_undo())
    tables = request.tables_in(root)
    return _said(
        ctx,
        kind,
        words.put_back(done, _link(ctx)),
        {"ok": True, "file": done["file"]},
        alone=bool(tables) and _kept_back(ctx, root, tables[0]),
    )


def paper_front(ctx: ActionContext, arguments: dict) -> ActionResult:
    """Set title and authors, in the person's own words."""
    kind = request.FRONT
    root = _root(ctx)
    turn = ctx.small or ctx.asked or request.SmallTurn()
    front = turn.front or front_matter.read(turn.message)
    front = front or front_matter.of_ai(arguments, turn.message)
    if root is None or not front:
        return _failed(ctx, kind, front_words.ask(["title", "authors"]))
    said = " ".join([front.title, *(a.name + a.affiliation for a in front.authors)])
    if shown_names.writes_japanese(said) and not paper.can_be_japanese():
        return _failed(ctx, kind, front_words.no_japanese())
    try:
        refused = paper.set_front(root, front)
        left = front_matter.still_sample(paper.workspace_of(root))
    except paper.CannotWrite as exc:
        return _failed(ctx, kind, words.cannot_write(str(exc)))
    except OSError:
        logger.exception("title or authors of %s not written", ctx.project_ref)
        return _failed(ctx, kind, front_words.not_written())
    answer = front_words.front_set(front, refused, left)
    return _said(ctx, kind, answer, {"ok": not refused})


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
    ready = words.pdf_ready(_link(ctx)(shown), _pages(pdf))
    if left := front_matter.still_sample(paper.workspace_of(root)):
        ready += "\n\n" + front_words.ask(left)
    return _said(
        ctx,
        kind,
        ready,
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
    said = questions.traceable(turn.message)
    # The number the person wrote; the model's own reading only if he wrote it.
    number = next((n for n in asked if n in said), "") or next(iter(said or asked), "")
    if not number or root is None:
        answer = origin.not_known()
    else:
        answer = origin.ask_clew(root, recorded_run.project_store(ctx), number)
    return _said(
        ctx,
        kind,
        origin_words.origin_of(
            number or "?",
            answer,
            str(root or ""),
            results=paper.comparisons(root) if root is not None else [],
            zone=turn.time_zone,
            paper=f"/apps/live-paper/?{urlencode({'project': ctx.project_ref})}",
        ),
        {"ok": True, "known": answer["known"]},
        alone=answer["known"] and _kept_back(ctx, root, _source_of(answer)),
    )


def about_result(ctx: ActionContext, arguments: dict) -> ActionResult:
    """A question about the last result, answered from its file."""
    kind = request.ABOUT
    root = _root(ctx)
    turn = ctx.small or ctx.asked or request.SmallTurn()
    made = paper.comparisons(root)[:1] if root is not None else []
    if not made:
        return _failed(ctx, kind, words.no_table([]))
    result = made[0]["result"]
    table = root / str(result.get("table") or "")
    named = turn.rows or questions.rows_named(turn.message, table)
    topics = turn.topics or questions.topics_of(turn.message, named)
    shown = shown_names.with_shown(shown_names.load(root), result, reads())
    if topics:
        answer = result_words.answer(shown, topics, named, _link(ctx))
    else:
        answer = result_words.cannot_answer()
    alone = bool(topics) and _kept_back(ctx, root, result.get("table") or "")
    return _said(ctx, kind, answer, {"ok": True}, alone=alone)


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
    request.NAMES: AssistantAction(
        name="shown_names",
        app=APP,
        title=gettext_noop("Use your names and your language"),
        description=(
            "Shows a column or a group under the name the user wants, and writes "
            "the paper in Japanese or English. The figure and the paragraph follow."
        ),
        parameters=_object(
            names={"type": "array", "items": _object(name=_TEXT, shown=_TEXT)},
            language={"type": "string", "enum": ["ja", "en"]},
        ),
        run=use_names,
        needs_edit=True,
        package="writer",
        timeout_seconds=300,
    ),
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
    request.BACK: AssistantAction(
        name="paper_undo",
        app=APP,
        title=gettext_noop("Undo the last change of the paper"),
        description=(
            "Brings back the results paragraph as it was before the last change "
            "or removal."
        ),
        run=paper_back,
        needs_edit=True,
        package="writer",
        timeout_seconds=60,
    ),
    request.FRONT: AssistantAction(
        name="paper_front",
        app=APP,
        title=gettext_noop("Set title and authors"),
        description=(
            "Sets the title and the authors of the paper. Copy the user's own words; "
            "leave out what he did not write."
        ),
        parameters=_object(
            title=_TEXT,
            authors={
                "type": "array",
                "items": _object(name=_TEXT, affiliation=_TEXT),
            },
            email=_TEXT,
        ),
        run=paper_front,
        needs_edit=True,
        package="writer",
        timeout_seconds=60,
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
    request.ABOUT: AssistantAction(
        name="about_result",
        app=APP,
        title=gettext_noop("Answer from the result"),
        description=(
            "Answers a question about the last comparison: which rows were used, "
            "which test and why, means, difference. Calculates nothing."
        ),
        run=about_result,
        package="stats",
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
