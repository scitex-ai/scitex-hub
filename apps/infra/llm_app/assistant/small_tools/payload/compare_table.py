#!/usr/bin/env python3
# File: scripts/compare_table.py

"""Reads the table for compare_groups.py: its columns, its groups, its rows.

Which rows go into the calculation, which do not and why, and which have a remark:
that is said here once, for the answer, the results file and the paper.
"""

import re
from pathlib import Path

import scitex_io as sio

MAX_GROUPS = 10
MAX_ROWS = 100_000
_PERSON = re.compile(
    r"^(id|no\.?|番号|participants?|subjects?|samples?|specimens?|sub|参加者|被験者|対象者"
    r"|患者|個体|試験片|試料|検体|標本)"
    r"([ _-]?(id|no\.?|番号|名))?$",
    re.IGNORECASE,
)


#: A column of remarks: named so, or text in few of its rows.
_REMARK = re.compile(r"備考|メモ|注記?|コメント|\b(?:remarks?|notes?|comments?)\b", re.I)


class CannotCompare(ValueError):
    """The table alone does not say what to compare; ``choices`` says between what."""

    def __init__(self, reason, **choices):
        super().__init__(reason)
        self.reason, self.choices = reason, choices


def encoding_of(path):
    """The encoding of a text table: Excel in Japan writes cp932."""
    raw = Path(path).read_bytes()
    for name in ("utf-8-sig", "cp932"):
        try:
            raw.decode(name)
        except UnicodeDecodeError:
            continue
        return name
    raise CannotCompare("encoding")


def load_table(path):
    """The table as a DataFrame, its column names without outer spaces."""
    if Path(path).suffix.lower() in (".xlsx", ".xls"):
        table = sio.load(path)
        if isinstance(table, dict):
            table = next(iter(table.values()))
    else:
        table = sio.load(path, encoding=encoding_of(path))
    if len(table) > MAX_ROWS:
        raise CannotCompare("too_long", rows=len(table), most=MAX_ROWS)
    table = table.dropna(how="all")
    table.columns = [str(c).strip() for c in table.columns]
    return table


def _numbers(column):
    """The column as numbers, or None when it is not (nearly all) numbers."""
    import pandas as pd

    given = column.dropna()
    found = pd.to_numeric(given, errors="coerce")
    if not len(given) or found.notna().mean() < 0.8:
        return None
    return pd.to_numeric(column, errors="coerce")


def _counts_rows(name, column):
    """A number per person or row (1, 2, 3 ...) measures nothing."""
    if _PERSON.match(name):
        return True
    values = column.dropna()
    steps = values.diff().dropna()
    return len(values) > 3 and values.is_unique and bool((steps == 1).all())


def columns_of(table):
    """``(group columns, value columns, person column)`` the table offers."""
    groups, values, person = [], [], None
    for name in table.columns:
        column = table[name]
        if _PERSON.match(name):
            person = person or name
            continue
        numbers = _numbers(column)
        sizes = column.dropna().value_counts()
        splits = 2 <= len(sizes) <= MAX_GROUPS and sizes.min() >= 2
        if numbers is None:
            if splits:
                groups.append(name)
        elif _counts_rows(name, numbers):
            continue
        elif splits and len(sizes) == 2 and (numbers.dropna() % 1 == 0).all():
            groups.append(name)  # groups written as 0 and 1
        else:
            values.append(name)
    return groups, values, person


def _is_paired(table, group, person):
    """Whether each person stands once in every group."""
    if person is None:
        return False
    rows = table[[person, group]].dropna()
    if rows.duplicated().any():
        return False
    per_person = rows.groupby(person)[group].nunique()
    return len(per_person) > 1 and bool((per_person == rows[group].nunique()).all())


def _row_name(table, person, index):
    """What a row is called in the table, and its line in the file."""
    name = table.at[index, person] if person else ""
    named = name == name and name is not None
    return {"name": str(name).strip() if named else "", "line": int(index) + 2}


def _remarks(table, others):
    """``{row: text}`` of the columns that hold remarks."""
    found = {}
    for column in table.columns:
        texts = table[column].dropna()
        few = 0 < len(texts) <= 0.3 * len(table) and _numbers(table[column]) is None
        if column in others or not (few or _REMARK.search(str(column))):
            continue
        for index, text in texts.items():
            if str(text).strip():
                found.setdefault(index, []).append(str(text).strip()[:60])
    return {index: ", ".join(texts) for index, texts in found.items()}


def _why(table, index, column):
    """Why a value was not used."""
    given = table.at[index, column]
    if given != given or not str(given).strip():
        return {"why": "no_value"}
    if _numbers(table.loc[[index], column]) is None:
        return {"why": "not_a_number", "text": str(given)[:40]}
    return {"why": "no_partner"}


def rows_of(table, used, group, value, person):
    """Which rows went into the calculation, which not and why, and which have a
    remark although they did."""
    remarks = _remarks(table, {group, value, person})
    left, marked = [], []
    for index in table.index:
        row = _row_name(table, person, index)
        if index in remarks:
            row["remark"] = remarks[index]
        if index in used:
            if index in remarks:
                marked.append(row)
            continue
        row.update(_why(table, index, value))
        if row["why"] == "no_partner" and table.at[index, group] != table.at[index, group]:
            row["why"] = "no_group"
        left.append(row)
    return {"read": len(table), "used": len(used), "left_out": left, "marked": marked}


def cells_of(table, used):
    """The same for a table with one column per group: its cells. The empty end of a
    shorter column is no cell."""
    left, read = [], 0
    for column, rows in used.items():
        numbers = table[column].dropna()
        for index in table.index[: list(table.index).index(numbers.index[-1]) + 1]:
            read += 1
            if index in rows:
                continue
            cell = {"name": column, "line": int(index) + 2}
            left.append({**cell, **_why(table, index, column)})
    return {"read": read, "used": read - len(left), "left_out": left, "marked": []}


def split_groups(table, group="", value="", paired=False):
    """What is compared: ``{name: values}``, the columns' names, and the design."""
    for name in (group, value):
        if name and name not in table.columns:
            raise CannotCompare("no_column", column=name, columns=list(table.columns))
    groups, values, person = columns_of(table)
    if not group and not value and not groups and len(values) == 2:
        # One column per group.
        data = {name: _numbers(table[name]) for name in values}
        if not paired:
            data = {name: column.dropna() for name, column in data.items()}
        if paired:  # a pair needs both values
            whole = table[values].apply(_numbers).notna().all(axis=1)
            data = {name: column[whole] for name, column in data.items()}
        found = {name: [float(v) for v in column] for name, column in data.items()}
        chosen = {"group": "", "value": "", "paired": bool(paired)}
        used = {name: set(column.index) for name, column in data.items()}
        return found, {**chosen, "rows": cells_of(table, used)}
    if not group:
        choices = [name for name in groups if name != value]
        if len(choices) != 1:
            raise CannotCompare("group_column", columns=choices or list(table.columns))
        group = choices[0]
    if not value:
        choices = [name for name in values if name != group]
        if len(choices) != 1:
            raise CannotCompare("value_column", columns=choices or list(table.columns))
        value = choices[0]
    numbers = _numbers(table[value])
    if numbers is None:
        raise CannotCompare("not_numbers", column=value)
    rows = table.assign(**{value: numbers})
    paired = bool(paired) or _is_paired(rows, group, person)
    names = list(rows[group].dropna().unique())
    usable = rows.dropna(subset=[group, value])
    if paired and person is not None:
        rows = rows.sort_values(person, kind="stable")
        whole = usable.groupby(person)[group].nunique() == len(names)
        usable = usable[usable[person].isin(whole[whole].index)]
    elif paired:  # by their order: a pair needs a value in every group
        order = rows.dropna(subset=[group]).groupby(group, sort=False).cumcount()
        empty = set(order[rows[value].reindex(order.index).isna()])
        usable = usable[~order.reindex(usable.index).isin(empty)]
    rows = rows.loc[[i for i in rows.index if i in set(usable.index)]]
    found = {str(n): [float(v) for v in rows.loc[rows[group] == n, value]] for n in names}
    if not 2 <= len(found) <= MAX_GROUPS:
        raise CannotCompare("groups", column=group, count=len(found))
    if min(len(v) for v in found.values()) < 2:
        raise CannotCompare("too_few", counts={k: len(v) for k, v in found.items()})
    by = (person or "") if paired else ""
    chosen = {"group": group, "value": value, "paired": paired, "paired_by": by}
    chosen["rows"] = rows_of(table, set(rows.index), group, value, person)
    return found, chosen


# EOF
