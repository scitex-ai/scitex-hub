#!/usr/bin/env python3
# File: scripts/compare_groups.py

"""Compare the groups of one table: test, figure, results file, registered numbers.

Run it again from the project root:

    python scripts/compare_groups.py --table data.csv --group group --value time

One recorded run (scitex-session) does this:

  1. reads the table through scitex-io, so the read is recorded;
  2. scitex-stats picks the test from the design and the data, before any
     p-value is seen, and runs it;
  3. saves results/<name>.json and figures/<name>.png (FigRecipe);
  4. registers every number a text may quote as a claim (scitex-writer ->
     scitex-clew) with the results file as its source.

Without --group and --value the columns are found in the table; when more than
one choice is possible the script says which, and calculates nothing.

This file knows nothing of the program that starts it, so it can move into a
package as it is.
"""

import hashlib
import json
import re
from pathlib import Path

import scitex_io as sio
import scitex_session as sess

#: The line of the output that the caller reads.
MARK = "SCITEX_COMPARE_RESULT "
MAX_GROUPS = 10
MAX_ROWS = 100_000
_PERSON = re.compile(
    r"^(id|no\.?|番号|participants?|subjects?|sample|sub|参加者|被験者|対象者|患者|個体)"
    r"([ _-]?(id|no\.?|番号|名))?$",
    re.IGNORECASE,
)


class CannotCompare(ValueError):
    """The table alone does not say what to compare; ``choices`` says between what."""

    def __init__(self, reason, **choices):
        super().__init__(reason)
        self.reason, self.choices = reason, choices


# ---------------------------------------------------------------- the table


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
        found = {name: [float(v) for v in column] for name, column in data.items()}
        return found, {"group": "", "value": "", "paired": bool(paired)}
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
    if paired and person is not None:
        rows = rows.sort_values(person, kind="stable")
    found = {}
    for name in rows[group].dropna().unique():
        column = rows.loc[rows[group] == name, value]
        if not paired:
            column = column.dropna()
        found[str(name)] = [float(v) for v in column]
    if not 2 <= len(found) <= MAX_GROUPS:
        raise CannotCompare("groups", column=group, count=len(found))
    if min(len(v) for v in found.values()) < 2:
        raise CannotCompare("too_few", counts={k: len(v) for k, v in found.items()})
    by = (person or "") if paired else ""
    return found, {"group": group, "value": value, "paired": paired, "paired_by": by}


# ---------------------------------------------------------------- the numbers


def _digits(groups):
    """Decimals a mean is written with: one more than the data have, at most 3."""
    most = 0
    for values in groups.values():
        for v in values[:1000]:
            text = f"{v:.6f}".rstrip("0")
            most = max(most, len(text.partition(".")[2]))
    return min(3, most + 1)


def compare(groups, paired):
    """Summary of each group and the one test chosen before seeing a p-value."""
    import pandas as pd
    import scitex_stats as ss

    # The second group minus the first, so that a plus means "more than before".
    ordered = dict(reversed(groups.items())) if len(groups) == 2 else groups
    design = "paired" if paired else "independent"
    ran = ss.run_all_applicable(ordered, design=design)
    primary = ran.get("primary_test")
    if not primary:
        raise CannotCompare("no_test")
    test = next(r for r in ran["results"] if r["test_id"] == primary)
    if test.get("error"):
        raise CannotCompare("no_test")
    digits = _digits(groups)
    summary = []
    for number, (name, values) in enumerate(groups.items(), 1):
        column = pd.Series(values).dropna()
        summary.append(
            {
                "id": f"g{number}",
                "name": name,
                "n": int(len(column)),
                "mean": round(float(column.mean()), digits),
                "sd": round(float(column.std(ddof=1)), digits),
                "median": round(float(column.median()), digits),
            }
        )
    result = {"groups": summary, "test": _test_numbers(test)}
    if len(groups) == 2:
        first, second = (pd.Series(v).dropna().mean() for v in groups.values())
        result["difference"] = round(float(second - first), digits)
        # A text says "higher" or "lower", and quotes the size.
        result["difference_size"] = abs(result["difference"])
    return result, test


def _test_numbers(test):
    def rounded(value, digits=2):
        return None if value is None else round(float(value), digits)

    df = test.get("df")
    if isinstance(df, (list, tuple)):
        df = [rounded(v) for v in df]
    elif df is not None:
        df = rounded(df)
    p = float(test["pvalue"])
    return {
        "id": test["test_id"],
        "name": test["label"],
        "symbol": test.get("stat_symbol") or "",
        "statistic": rounded(test["statistic"]),
        "df": df,
        "p": float(f"{p:.3g}"),
        "p_text": "< .001" if p < 0.001 else f"= {p:.3f}".replace("0.", ".", 1),
        "significant": bool(p < 0.05),
        "effect_size": rounded(test.get("effect_size")),
        "effect_name": test.get("effect_size_metric") or "",
        "apa": test.get("apa_plain") or "",
    }


def shown_name(names, name, language):
    """The person's own name for a column or group, else the one in the table."""
    given = names.get(name) or {}
    if language == "ja":
        return given.get("ja") or given.get("en") or name
    return given.get("en") or name


def draw(groups, test, value_label):
    """Points, box and 95 % interval of each group, with the test's p."""
    import scitex_stats as ss
    from scitex_stats.reporting._pdf._figure import register_cjk_fonts

    spec = ss.plot_spec(
        test,
        groups=[[v for v in values if v == v] for values in groups.values()],
        group_names=list(groups),
        y_label=value_label or "Value",
    )
    known = register_cjk_fonts() + spec["style"].get("font_family_cjk", [])
    spec["style"]["font_family_cjk"] = list(dict.fromkeys(known))
    return ss.plot(spec)


def slug_of(table_path):
    """A name for the files and claims: letters and digits of the table's name."""
    stem = Path(table_path).stem
    plain = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")
    if plain and plain[0].isalpha() and stem.isascii():
        return plain[:40]
    return "table_" + hashlib.sha256(stem.encode()).hexdigest()[:6]


#: Tests of ranks: a text gives the medians; the others go with the means.
RANK_TESTS = {"mannwhitneyu", "brunner_munzel", "wilcoxon", "kruskal", "friedman"}


def claims_of(slug, result, source):
    """Every number a text quotes, each pointing at its place in the results."""
    claims = []

    def add(name, value, pointer, context, template=None):
        if value is None:
            return
        shown = {"value": value, **({"template": template} if template else {})}
        claims.append(
            {
                "claim_id": f"{slug}_{name}",
                "claim_type": "value",
                "value": shown,
                "context": context,
                "output_file": source,
                "source_keys": {"value": {"pointer": pointer}},
            }
        )

    for index, group in enumerate(result["groups"]):
        ranks = result["test"]["id"] in RANK_TESTS
        for key in ("n", "mean", "median") if ranks else ("n", "mean", "sd"):
            context = f"{key} of {group['name']}"
            pointer = f"/groups/{index}/{key}"
            add(f"{group['id']}_{key}", group[key], pointer, context)
    if "difference_size" in result:
        size = result["difference_size"]
        add("difference", size, "/difference_size", "difference of the means")
    test = result["test"]
    add("statistic", test["statistic"], "/test/statistic", test["name"])
    if not isinstance(test["df"], list):
        add("df", test["df"], "/test/df", f"degrees of freedom, {test['name']}")
    else:
        for i, df in enumerate(test["df"]):
            add(
                f"df{i + 1}", df, f"/test/df/{i}", f"degrees of freedom, {test['name']}"
            )
    add("p", test["p"], "/test/p", f"p of {test['name']}", template=test["p_text"])
    add("effect", test["effect_size"], "/test/effect_size", test["effect_name"])
    return claims


def register(workspace, claims):
    """Register the claims, or stop: a number nobody can trace is not handed on."""
    import scitex_writer as sw

    done = sw.claim.add_many(workspace, claims)
    if not done.get("success"):
        raise RuntimeError(f"the numbers were not registered: {done.get('error')}")


# ---------------------------------------------------------------- the run


@sess.session
def main(
    table: str = "",
    group: str = "",
    value: str = "",
    paired: bool = False,
    workspace: str = "",
    names: str = "",
    language: str = "en",
    CONFIG=sess.INJECTED,
    plt=sess.INJECTED,
    COLORS=sess.INJECTED,
    rngg=sess.INJECTED,
    logger=sess.INJECTED,
):
    """Compare the groups of a table and register the numbers."""
    try:
        data = load_table(table)
        groups, chosen = split_groups(data, group, value, paired)
        result, test = compare(groups, chosen["paired"])
    except CannotCompare as exc:
        asked = {"ok": False, "reason": exc.reason, **exc.choices}
        print(MARK + json.dumps(asked, ensure_ascii=False, default=str), flush=True)
        return 0
    slug = slug_of(table)
    results_path, figure_path = f"./results/{slug}.json", f"./figures/{slug}.png"
    result = {"table": table, **chosen, **result}
    sio.save(result, results_path, symlink_from_cwd=True)
    own = (sio.load(names) if names else {}).get("names") or {}
    drawn = {shown_name(own, name, language): v for name, v in groups.items()}
    if len(drawn) < len(groups):  # one name for two groups
        drawn = groups
    figure = draw(drawn, test, shown_name(own, chosen["value"], language))
    sio.save(figure.figure, figure_path, symlink_from_cwd=True)
    claims = claims_of(slug, result, results_path.removeprefix("./"))
    if workspace:
        register(workspace, claims)
    done = {
        "ok": True,
        "name": slug,
        "results": results_path.removeprefix("./"),
        "figure": figure_path.removeprefix("./"),
        "registered": bool(workspace),
        "run": str(CONFIG["ID"]),
        "result": result,
    }
    print(MARK + json.dumps(done, ensure_ascii=False, default=str), flush=True)
    return 0


if __name__ == "__main__":
    main()

# EOF
