#!/usr/bin/env python3
# File: scripts/compare_groups.py

"""Compare the groups of one table: test, figure, results file, registered numbers.

Run it again from the project root:

    python scripts/compare_groups.py --table data.csv --group group --value time

One recorded run (scitex-session) reads the table, lets scitex-stats pick the test
from the design and the data before any p-value is seen, saves results/<name>.json
and .csv and figures/<name>.png (FigRecipe), and registers every number a text may
quote as a claim (scitex-writer -> scitex-clew) with the results as its source.

Without --group and --value the columns are found in the table; when more than one
choice is possible the script says which, and calculates nothing. It knows nothing
of the program that starts it.
"""

import hashlib
import json
import re
from pathlib import Path

import scitex_io as sio
import scitex_session as sess
from compare_table import CannotCompare, load_table, split_groups

#: The line of the output that the caller reads.
MARK = "SCITEX_COMPARE_RESULT "


@sio.register_saver(".json")
def _readable_json(obj, path, **_options):
    """JSON a person can read: 引張強さ stays 引張強さ."""

    def plain(value):
        return value.tolist() if hasattr(value, "tolist") else str(value)

    text = json.dumps(obj, ensure_ascii=False, indent=2, default=plain)
    Path(path).write_text(text + "\n", encoding="utf-8")


# ---------------------------------------------------------------- the numbers


def _digits(groups):
    """Decimals a mean is written with: one more than the data have, at most 3."""
    most = 0
    for values in groups.values():
        for v in values[:1000]:
            text = f"{v:.6f}".rstrip("0")
            most = max(most, len(text.partition(".")[2]))
    digits = min(3, most + 1)
    if len(groups) == 2:
        # 582.8 and 511.1 beside "71.6 higher": one more digit, until a reader who
        # subtracts gets the difference that stands there.
        first, second = (sum(v) / len(v) for v in map(_filled, groups.values()))
        for more in range(3):
            d = digits + more
            apart = round(second, d) - round(first, d) - round(second - first, d)
            if abs(apart) < 0.5 * 10**-d:
                return d
    return digits


def _filled(values):
    return [v for v in values if v == v]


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
        # scitex-stats got the second group first: its n1, n2, X and Y are named.
        one, two = groups
        apa = re.sub(r", n₁ = .*$", "", result["test"]["apa"])
        apa = apa.replace("P(X > Y)", f"P({two} > {one})")
        sizes = ", ".join(f"n({g['name']}) = {g['n']}" for g in summary)
        result["test"]["apa"] = apa if paired else f"{apa}, {sizes}"
        result["test"]["direction"] = f"{two} - {one}"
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
    rows = result.get("rows") or {}
    if rows.get("left_out"):
        add("rows_read", rows["read"], "/rows/read", "rows of the table")
        missing = rows["read"] - rows["used"]
        add("rows_left_out", missing, "/rows_left_out", "rows without a usable value")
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


def as_table(result):
    """The same numbers as rows of a table, for a spreadsheet."""
    import pandas as pd

    lines = [
        (key, group["name"], group[key])
        for key in ("n", "mean", "sd", "median")
        for group in result["groups"]
    ]
    if "difference" in result:
        lines.append(("difference", result["test"]["direction"], result["difference"]))
    test = result["test"]
    lines.append(("test", "", test["name"]))
    lines += [(key, "", test[key]) for key in ("statistic", "df", "p")]
    lines.append((test["effect_name"] or "effect size", "", test["effect_size"]))
    for row in (result.get("rows") or {}).get("left_out", []):
        what = row.get("remark") or row.get("text") or row["why"]
        lines.append(("row left out", row["name"] or f"line {row['line']}", what))
    return pd.DataFrame(lines, columns=["quantity", "group", "value"])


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
    if "rows" in result:
        result["rows_left_out"] = result["rows"]["read"] - result["rows"]["used"]
    sio.save(result, results_path, symlink_from_cwd=True)
    sheet_path = f"./results/{slug}.csv"  # utf-8-sig: Excel reads Japanese in it
    sio.save(as_table(result), sheet_path, symlink_from_cwd=True, encoding="utf-8-sig")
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
        "sheet": sheet_path.removeprefix("./"),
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
