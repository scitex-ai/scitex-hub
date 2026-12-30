"""The recorded comparison's own numbers against an independent calculation.

scipy is used here only, to check. An engineer found "n1 = 13, n2 = 14" in a results
file whose first group has 14 rows (2026-12-25): the script hands scitex-stats the
second group first. Unequal groups in both orders show whether more is swapped.
"""

import importlib.util
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from apps.infra.llm_app.assistant import small_tools

PAYLOAD = Path(small_tools.__file__).parent / "payload"


@pytest.fixture(scope="module")
def script():
    """compare_groups.py as a module, with its helper beside it."""
    sys.path.insert(0, str(PAYLOAD))
    try:
        spec = importlib.util.spec_from_file_location(
            "compare_groups_under_test", PAYLOAD / "compare_groups.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path.remove(str(PAYLOAD))
        sys.modules.pop("compare_table", None)


def _samples(kind):
    rng = np.random.default_rng(3)
    if kind == "normal":
        a, b = rng.normal(50, 4, 14), rng.normal(57, 7, 13)
    elif kind == "skewed":
        a, b = rng.exponential(3, 14) + 1, rng.exponential(9, 13) + 4
    else:
        a = rng.normal(50, 4, 13)
        b = a + 2.3 + rng.normal(0, 1.5, 13)
    return [round(float(v), 1) for v in a], [round(float(v), 1) for v in b]


def _own(test_id, first, second):
    """Statistic, p and effect of the second against the first group, by scipy."""
    x, y = np.array(first), np.array(second)
    if test_id in ("ttest_welch", "ttest_ind"):
        found = stats.ttest_ind(y, x, equal_var=test_id == "ttest_ind")
        spread = (len(x) - 1) * x.var(ddof=1) + (len(y) - 1) * y.var(ddof=1)
        d = (y.mean() - x.mean()) / math.sqrt(spread / (len(x) + len(y) - 2))
        return found.statistic, found.pvalue, d
    if test_id == "ttest_rel":
        found = stats.ttest_rel(y, x)
        return found.statistic, found.pvalue, (y - x).mean() / (y - x).std(ddof=1)
    if test_id == "brunner_munzel":
        found = stats.brunnermunzel(y, x)
        more = np.mean([(v > w) + 0.5 * (v == w) for v in y for w in x])
        return found.statistic, found.pvalue, more
    if test_id == "mannwhitneyu":
        found = stats.mannwhitneyu(y, x, alternative="two-sided")
        more = 2 * found.statistic / (len(x) * len(y)) - 1
        return found.statistic, found.pvalue, more
    raise AssertionError(f"no independent calculation for {test_id}")


@pytest.mark.parametrize("swapped", [False, True], ids=["A-then-B", "B-then-A"])
@pytest.mark.parametrize("kind", ["normal", "skewed", "paired"])
def test_statistic_p_and_effect_agree_in_both_orders(script, kind, swapped):
    # Arrange
    a, b = _samples(kind)
    groups = {"B": b, "A": a} if swapped else {"A": a, "B": b}
    # Act
    result, _raw = script.compare(groups, kind == "paired")
    test = result["test"]
    statistic, p, effect = _own(test["id"], *groups.values())
    # Assert
    assert (test["statistic"], test["p"], test["effect_size"]) == (
        pytest.approx(statistic, abs=0.006),
        pytest.approx(p, rel=0.01),
        pytest.approx(effect, abs=0.012),
    ), test


@pytest.mark.parametrize("swapped", [False, True], ids=["A-then-B", "B-then-A"])
def test_each_group_keeps_its_own_numbers_and_the_direction(script, swapped):
    # Arrange
    a, b = _samples("normal")
    groups = {"B": b, "A": a} if swapped else {"A": a, "B": b}
    # Act
    result, _raw = script.compare(groups, False)
    shown = {g["name"]: (g["n"], g["mean"], g["sd"]) for g in result["groups"]}
    # Assert
    assert (
        shown["A"],
        shown["B"],
        result["difference"],
        result["test"]["direction"],
    ) == (
        (
            14,
            pytest.approx(np.mean(a), abs=0.006),
            pytest.approx(np.std(a, ddof=1), abs=0.006),
        ),
        (
            13,
            pytest.approx(np.mean(b), abs=0.006),
            pytest.approx(np.std(b, ddof=1), abs=0.006),
        ),
        pytest.approx((np.mean(a) - np.mean(b)) * (1 if swapped else -1), abs=0.006),
        "A - B" if swapped else "B - A",
    )


@pytest.mark.parametrize("swapped", [False, True], ids=["A-then-B", "B-then-A"])
@pytest.mark.parametrize("kind", ["normal", "skewed"])
def test_the_text_of_the_test_names_the_groups(script, kind, swapped):
    # Arrange
    a, b = _samples(kind)
    groups = {"B": b, "A": a} if swapped else {"A": a, "B": b}
    # Act
    text = script.compare(groups, False)[0]["test"]["apa"]
    # Assert
    assert ("n(A) = 14" in text, "n(B) = 13" in text, "n₁" in text, "X >" in text) == (
        True,
        True,
        False,
        False,
    ), text


def test_three_groups_agree_with_an_independent_calculation(script):
    # Arrange
    a, b = _samples("normal")
    c = [v + 1.5 for v in a[:9]]
    # Act
    test = script.compare({"A": a, "B": b, "C": c}, False)[0]["test"]
    own = {
        "anova": lambda: stats.f_oneway(a, b, c),
        "kruskal": lambda: stats.kruskal(a, b, c),
        "welch_anova": lambda: stats.f_oneway(a, b, c, equal_var=False),
    }[test["id"]]()
    # Assert
    assert (test["statistic"], test["p"]) == (
        pytest.approx(own.statistic, abs=0.006),
        pytest.approx(own.pvalue, rel=0.02),
    )


def test_a_reader_who_subtracts_the_means_gets_the_difference(script):
    # Arrange: 582.75 and 511.10; rounded once, 582.8 - 511.1 is not 71.6.
    groups = {
        "control": [511.0, 511.2, 511.1, 511.1],
        "sleep_loss": [582.0, 583.0, 583.0, 583.0],
    }
    # Act
    result, _raw = script.compare(groups, False)
    first, second = (g["mean"] for g in result["groups"])
    # Assert
    assert (round(second - first, 6), result["difference"]) == (71.65, 71.65)


ENGINEER = (
    "試験片,合金,引張強さ (MPa),備考\n"
    + "".join(f"A-{i:02},A,{410 + i * 1.3:.1f},\n" for i in range(1, 7))
    + "".join(
        f"B-{i:02},B,{'' if i == 6 else f'{420 + i * 1.7:.1f}'},"
        f"{ {2: '再試験', 6: '測定できず'}.get(i, '') }\n"
        for i in range(1, 7)
    )
)


def _read(script, tmp_path, text, name="t.csv", **more):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return script.split_groups(script.load_table(str(path)), **more)


def test_rows_left_out_and_rows_with_a_remark_are_recorded(script, tmp_path):
    # Arrange
    # Act
    groups, chosen = _read(script, tmp_path, ENGINEER)
    # Assert
    assert (chosen["rows"], len(groups["B"])) == (
        {
            "read": 12,
            "used": 11,
            "left_out": [
                {"name": "B-06", "line": 13, "remark": "測定できず", "why": "no_value"}
            ],
            "marked": [{"name": "B-02", "line": 9, "remark": "再試験"}],
        },
        5,
    )


def test_a_value_that_is_no_number_is_named(script, tmp_path):
    # Arrange
    rows = [("a", v) for v in (1.5, 2.5, 3.1, 4, 5)] + [
        ("b", v) for v in (3, 5.5, 6, 7)
    ]
    text = "g,v\n" + "".join(f"{g},{v}\n" for g, v in rows) + "b,broken\n"
    # Act
    _groups, chosen = _read(script, tmp_path, text)
    # Assert
    assert chosen["rows"]["left_out"] == [
        {"name": "", "line": 11, "why": "not_a_number", "text": "broken"}
    ]


def test_a_person_without_one_of_the_two_values_is_left_out_of_both(script, tmp_path):
    # Arrange
    text = "id,time,v\n" + "".join(
        f"{i},{t},{v}\n"
        for i, (x, y) in enumerate([(1.5, 2), (2, 4), (3, 4.5), (4, ""), (5, 9)], 1)
        for t, v in (("pre", x), ("post", y))
    )
    # Act
    groups, chosen = _read(script, tmp_path, text)
    left = [(row["name"], row["why"]) for row in chosen["rows"]["left_out"]]
    # Assert
    assert (groups, left) == (
        {"pre": [1.5, 2.0, 3.0, 5.0], "post": [2.0, 4.0, 4.5, 9.0]},
        [("4", "no_partner"), ("4", "no_value")],
    )


def test_the_results_file_is_readable_and_has_a_table_beside_it(script, tmp_path):
    # Arrange
    groups, chosen = _read(script, tmp_path, ENGINEER)
    result = {**chosen, **script.compare(groups, False)[0]}
    # Act
    script.sio.save(result, str(tmp_path / "r.json"))
    text = (tmp_path / "r.json").read_text(encoding="utf-8")
    script.sio.save(
        script.as_table(result), str(tmp_path / "r.csv"), encoding="utf-8-sig"
    )
    table = pd.read_csv(tmp_path / "r.csv")
    # Assert
    assert (
        "引張強さ (MPa)" in text,
        "\\u" in text,
        json.loads(text)["value"],
        list(table.columns),
        table.loc[
            table["quantity"] == "row left out", ["group", "value"]
        ].values.tolist(),
    ) == (
        True,
        False,
        "引張強さ (MPa)",
        ["quantity", "group", "value"],
        [["B-06", "測定できず"]],
    )


# EOF
