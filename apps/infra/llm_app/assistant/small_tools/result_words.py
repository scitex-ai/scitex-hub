"""What the server says about a finished comparison: its rows, its test, its numbers.

Every sentence is filled from the results file. An AI that may not read the
person's file does not see it, so it cannot answer such a question; this does.
"""

from __future__ import annotations

from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from . import questions, words
from .results_paragraph import RANK_TESTS

#: Rows named one by one; the others are counted.
MAX_NAMED = 8

_WHY_NOT = {
    "no_value": gettext_noop("no value"),
    "no_group": gettext_noop("no group"),
    "no_partner": gettext_noop("its partner has no value"),
}
_WHY_TEST = {
    "ttest_welch": gettext_noop(
        "It compares the means of two separate groups and does not need the same "
        "spread in both. The values are spread evenly enough for a comparison of means."
    ),
    "ttest_ind": gettext_noop(
        "It compares the means of two separate groups with a similar spread."
    ),
    "ttest_rel": gettext_noop(
        "The same people were measured twice, so it compares each with himself."
    ),
    "welch_anova": gettext_noop(
        "It compares the means of three or more separate groups and does not need "
        "the same spread in all."
    ),
    "anova": gettext_noop(
        "It compares the means of three or more separate groups with a similar spread."
    ),
    "anova_rm": gettext_noop(
        "The same people were measured under three or more conditions."
    ),
}


def _row(row: dict) -> str:
    name = words.plain(row.get("name") or "")
    if not name:
        name = _("line %(line)s of the file") % {"line": row.get("line")}
    if row.get("why") == "not_a_number":
        why = _("“%(text)s” is no number") % {"text": words.plain(row.get("text"))}
    else:
        why = _(_WHY_NOT[row["why"]]) if row.get("why") in _WHY_NOT else ""
    notes = [n for n in (why, words.plain(row.get("remark") or "")) if n]
    return (
        _("%(row)s (%(notes)s)") % {"row": name, "notes": _(", ").join(notes)}
        if (notes)
        else name
    )


def _rows(rows: list[dict]) -> str:
    said = _(", ").join(_row(row) for row in rows[:MAX_NAMED])
    if len(rows) > MAX_NAMED:
        more = _("and %(count)d more") % {"count": len(rows) - MAX_NAMED}
        said = f"{said} {more}"
    return said


def rows_used(result: dict) -> str:
    """Always said: which rows are not in the numbers, and which have a remark."""
    rows = result.get("rows")
    if not isinstance(rows, dict):
        return ""
    left, marked = rows.get("left_out") or [], rows.get("marked") or []
    if left:
        said = _("Not used: %(rows)s. Used: %(used)d of %(read)d rows.") % {
            "rows": _rows(left),
            "used": rows["used"],
            "read": rows["read"],
        }
    else:
        said = _("All %(read)d rows of the table were used.") % {"read": rows["read"]}
    if marked:
        with_remark = _(
            "Rows with a remark: %(rows)s. They were used; tell me if they should not be."
        ) % {"rows": _rows(marked)}
        said = words.joined((said, with_remark))
    return said


def _named_rows(result: dict, named: dict[str, int]) -> str:
    """For each row the person names: in the numbers or not, and why."""
    rows = result.get("rows") or {}
    left = {row["line"]: row for row in rows.get("left_out") or []}
    marked = {row["line"]: row for row in rows.get("marked") or []}
    said = []
    for name, line in named.items():
        row = left.get(line) or marked.get(line) or {"name": name, "line": line}
        text = _("- %(row)s: used.") if line not in left else _("- %(row)s: not used.")
        said.append(text % {"row": _row({**row, "name": name})})
    return "\n".join(said)


def why_test(result: dict) -> str:
    test = result["test"]
    if test["id"] in RANK_TESTS:
        reason = _(
            "The values are not spread evenly, so it compares their ranks and not "
            "their means."
        )
    else:
        reason = _(_WHY_TEST[test["id"]]) if test["id"] in _WHY_TEST else ""
    chosen = _("It was chosen from the table before any p value was calculated.")
    return words.joined((reason, chosen))


def _test(result: dict) -> str:
    test = result["test"]
    name = _(words.TESTS.get(test["id"], test["name"]))
    return _("The test is %(test)s: %(numbers)s.") % {
        "test": name,
        "numbers": words.test_text(test),
    }


def answer(result: dict, topics: list[str], named: dict[str, int], link) -> str:
    """The answer to a question about *result*."""
    parts = []
    if named:
        parts.append(_named_rows(result, named))
    elif questions.ROWS in topics:
        parts.append(rows_used(result) or cannot_answer())
    if questions.TEST in topics or questions.WHY in topics:
        parts.append(_test(result))
    if questions.WHY in topics:
        parts.append(why_test(result))
    if questions.MEANS in topics or questions.ROWS in topics and not named:
        parts.append(words.group_lines(result))
    if questions.FOUND in topics:
        parts.append(words.finding(result))
    parts.append(
        _("This is from the result of %(table)s. Nothing was calculated again.")
        % {"table": link(result["table"])}
    )
    return "\n\n".join(p for p in parts if p)


def cannot_answer() -> str:
    """No topic of the result was recognised: what can be asked, and why the AI
    cannot help here."""
    return _(
        "About this result I can tell you: which rows were used, which test and why, "
        "the means and their spread, the difference and whether it is significant. "
        "The AI does not see your table or its results. If it may read them, "
        "right-click the file in the file list, choose “Grade” and then the lowest one."
    )


# EOF
