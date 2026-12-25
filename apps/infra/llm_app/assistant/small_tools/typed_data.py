"""A table the person typed or pasted into the message, as a file of the project.

People paste the rows of a spreadsheet, or write 「統制: 562 568 … 睡眠不足: 588 …」.
A model that copies forty numbers into a tool call loses some or runs out of its
reply, so the server takes them from the message itself, digit by digit.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

FILE = "data/typed_values.csv"
#: Fewer rows or values are an example in a sentence, not data.
MIN_ROWS, MIN_VALUES = 4, 3

_VALUE = r"-?\d+(?:\.\d+)?"
_GROUP = re.compile(
    r"([^\W\d][^\n:：,、。/|]{0,39}?)\s*[（(]?\s*(?:n\s*=\s*)?(?:\d+\s*(?:人|名|例|people))?\s*[)）]?"
    rf"\s*[:：]\s*((?:{_VALUE}[ \t,、，]+){{{MIN_VALUES - 1},}}{_VALUE})(?![\d.])"
)


def _pasted(message: str) -> list[list[str]]:
    """The longest run of lines that are rows of one table (comma or tab)."""
    best: list[list[str]] = []
    for mark in ("\t", ","):
        run: list[list[str]] = []
        for line in [*message.splitlines(), ""]:
            cells = next(csv.reader([line.strip()], delimiter=mark), [])
            if len(cells) >= 2 and (not run or len(cells) == len(run[0])):
                run.append([c.strip() for c in cells])
                continue
            if len(run) > len(best):
                best = run
            run = []
    if len(best) < MIN_ROWS + 1:
        return []
    # A first line of names is needed: without it nobody knows the columns.
    return best if not any(re.fullmatch(_VALUE, c) for c in best[0]) else []


def _listed(message: str) -> list[list[str]]:
    groups = _GROUP.findall(message)
    names = [name.strip(" 　-・") for name, _values in groups]
    if len(groups) < 2 or len(set(names)) != len(names) or not all(names):
        return []
    rows = [["group", "value"]]
    for name, (_name, values) in zip(names, groups):
        rows += [[name, value] for value in re.findall(_VALUE, values)]
    return rows


def rows_of(message: str) -> list[list[str]]:
    """The table in *message*, its first row the names; [] when there is none."""
    return _pasted(message or "") or _listed(message or "")


def save(root: Path, message: str) -> str:
    """Write the message's table into the project; its path, or "" without one."""
    from apps.infra.hub_api._files import write_atomically

    rows = rows_of(message)
    if not rows:
        return ""
    target = root / FILE
    if target.is_symlink() or not target.resolve().is_relative_to(root.resolve()):
        return ""
    text = io.StringIO()
    csv.writer(text, lineterminator="\n").writerows(rows)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(target, text.getvalue().encode("utf-8"))
    return FILE


# EOF
