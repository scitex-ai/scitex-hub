"""The work behind the steps: the recorded comparison and the written paragraph.

Used by the step that compares, the one that writes, and the one that changes
names or language, which does both again.
"""

from __future__ import annotations

from pathlib import Path

from ..actions import ActionContext
from . import paper, recorded_run, request, shown_names
from .english import meaning, word_for
from .results_paragraph import names_in

SCRIPT = "compare_groups.py"
MARK = "SCITEX_COMPARE_RESULT "


def _surroundings(root: Path, store, message: str) -> list[str]:
    """Where the run registers its numbers, and how the figure names things."""
    given = []
    if store is not None:
        try:
            workspace = paper.workspace_of(root)
            given += ["--workspace", str(workspace.relative_to(root))]
        except paper.CannotWrite:
            pass  # calculated all the same; the answer says it is not registered
    if shown_names.load(root)["names"]:
        language = shown_names.language_of(root, message)
        given += ["--names", shown_names.FILE, "--language", language]
    return given


def compare(ctx: ActionContext, root: Path, arguments: dict) -> tuple[str, dict]:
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
    given += _surroundings(root, store, turn.message)
    done = recorded_run.run(root, SCRIPT, given, store, mark=MARK)
    if done.get("reason") == "no_column":
        # The model named a column the table does not have: found from the table.
        kept = [a for a in given if not a.startswith(("--group=", "--value="))]
        done = recorded_run.run(root, SCRIPT, kept, store, mark=MARK)
    return table, done


def draw_again(ctx: ActionContext, root: Path, result: dict, message: str) -> dict:
    """The same comparison once more, for its figure: a new record, the same
    numbers under the same names of claims."""
    store = recorded_run.project_store(ctx)
    given = ["--table", result["table"]]
    for name in ("group", "value"):
        if result.get(name):
            given.append(f"--{name}={result[name]}")
    if result.get("paired"):
        given.append("--paired")
    given += _surroundings(root, store, message)
    return recorded_run.run(root, SCRIPT, given, store, mark=MARK)


def write(ctx, root: Path, made: dict, arguments: dict, message: str) -> dict:
    """Write the paragraph of *made* in the person's language, with his names."""
    kept = shown_names.load(root)
    language = shown_names.language_of(root, message, kept)
    store = recorded_run.project_store(ctx)
    given, chosen = _words(arguments, made["result"], message, kept, language)
    done = paper.write_results(root, store, made, given, language)
    return {**done, "words": chosen}


def _words(
    arguments: dict, result: dict, message: str, kept: dict, language: str
) -> tuple[dict, dict]:
    """``(a word for every name that needs one, those chosen here)``.

    The person's own name; else what a column's code means, beside the code. For
    an English paper also the model's word, when it was given the names, a common
    word this module knows, or "group 1". He reads which of these were chosen.
    """
    given = arguments.get("english_words")
    pairs, used, chosen = {}, {}, {}
    for item in given if isinstance(given, list) else []:
        if isinstance(item, dict):
            pairs[str(item.get("name") or "")] = str(item.get("english") or "")
    groups = [g["name"] for g in result["groups"]]
    for name in names_in(result):
        if own := shown_names.shown(kept, name, language):
            used[name] = own
        elif name == result.get("value") and (said := meaning(name, language)):
            used[name] = f"{said}（{name}）" if language == "ja" else f"{said} ({name})"
        elif language == "en" and not name.isascii():
            spare = "measured value"
            if name in groups:
                spare = f"group {groups.index(name) + 1}"
            used[name] = word_for(name, pairs.get(name, ""), message) or spare
            chosen[name] = used[name]
    return used, chosen


# EOF
