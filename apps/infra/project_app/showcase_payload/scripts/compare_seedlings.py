#!/usr/bin/env python3
# File: scripts/compare_seedlings.py

"""Compare the invented seedlings under two lamps and register the numbers.

Run it from the project root, after scripts/make_seedlings.py:

    python scripts/compare_seedlings.py

One recorded run (scitex-session)

  1. reads data/seedlings.csv;
  2. runs the test of config/COMPARISON.yaml with scitex-stats and checks the
     result by computing it a second time;
  3. saves the numbers of the comparison (results/seedling_comparison.json),
     the full report of the test (results/seedling_test_report.json) and the
     figure (figures/seedling_comparison.png);
  4. registers every number that the paper cites, with
     results/seedling_comparison.json as its source.

So the p-value in the text traces back: claim <-
results/seedling_comparison.json <- this run <- data/seedlings.csv <- the run
of scripts/make_seedlings.py. Check it with `clew verify`.

Without a claim store (``--no-claims``), step 4 is skipped.
"""

import figrecipe as fr
import numpy as np
import scitex_io as sio
import scitex_session as sess
import scitex_stats as ss
import scitex_writer as sw


def compare(height_a, height_b, cfg):
    """``(numbers, report)`` of lamp B against lamp A, from scitex-stats."""
    result = ss.run_test(
        cfg.NAME, data=height_b, data2=height_a, equal_var=cfg.EQUAL_VAR
    )
    check = ss.verify(result, data=height_b, data2=height_a)
    if not check["verified"]:
        raise RuntimeError(f"the test did not give the same result twice: {check}")
    report = ss.full_report(result, data=height_b, data2=height_a)
    low, high = report["ci"]
    numbers = {
        "test": report["method"],
        "alternative": result["alternative"],
        "n_a": len(height_a),
        "n_b": len(height_b),
        "mean_a_mm": float(np.mean(height_a)),
        "mean_b_mm": float(np.mean(height_b)),
        "difference_mm": float(np.mean(height_b) - np.mean(height_a)),
        "ci_percent": round(100 * report["ci_level"]),
        "difference_ci_low_mm": low,
        "difference_ci_high_mm": high,
        "cohens_d": report["effect_size"],
        "t": report["statistic"],
        "df": result["df"],
        "p": report["pvalue"],
    }
    return numbers, report


def plot_comparison(heights, numbers, cfg):
    """Every seedling, each lamp's mean, and the test between the lamps."""
    fig, ax = fr.subplots(
        axes_width_mm=cfg.AXES_WIDTH_MM,
        axes_height_mm=cfg.AXES_HEIGHT_MM,
        constrained_layout=False,
    )
    half = cfg.SPREAD / 2
    for x, height in enumerate(heights.values()):
        ax.scatter(x + np.linspace(-half, half, len(height)), height, color="gray")
        ax.plot([x - half, x + half], [np.mean(height)] * 2, color="black")
    ax.set_xticks(range(len(heights)))
    ax.set_xticklabels(
        [f"Lamp {lamp}\n(n = {len(height)})" for lamp, height in heights.items()]
    )
    ax.set_ylabel(cfg.Y_LABEL)
    test = fr.StatResult(
        p_value=numbers["p"],
        method=numbers["test"],
        statistic=numbers["t"],
        dof=numbers["df"],
        effect_size=numbers["difference_mm"],
        effect_name=cfg.EFFECT_NAME,
        ci=(numbers["difference_ci_low_mm"], numbers["difference_ci_high_mm"]),
        ci_level=numbers["ci_percent"],
        n=numbers["n_a"] + numbers["n_b"],
    )
    n, method, t, p, difference, interval = test.annotation(sep="|").split("|")
    lines = f"{method}, {n}\n{t}, {p}\n{difference} mm, {interval}"
    ax.add_stat_annotation(
        0, 1, stat=test, text=lines, fontfamily=ax.yaxis.label.get_fontfamily()
    )
    return fig


def claim_entry(entry, numbers, source):
    """One number of the config as a scitex-writer claim, rounded as printed."""
    value = round(numbers[entry["POINTER"].strip("/")], entry["DIGITS"])
    if value == 0:
        raise ValueError(f"{entry['ID']} would be printed as 0; give more DIGITS")
    return {
        "claim_id": entry["ID"],
        "claim_type": "value",
        "value": {"value": value},
        "context": entry["CONTEXT"],
        "output_file": source.removeprefix("./"),
        "source_keys": {"value": {"pointer": entry["POINTER"]}},
    }


@sess.session
def main(
    no_claims: bool = False,
    CONFIG=sess.INJECTED,
    plt=sess.INJECTED,
    COLORS=sess.INJECTED,
    rngg=sess.INJECTED,
    logger=sess.INJECTED,
):
    """Compare the two lamps, draw the figure and register the cited numbers."""
    P, cfg = CONFIG.PATH, CONFIG.COMPARISON

    table = sio.load(eval(P.DATA.SEEDLINGS))
    heights = {
        lamp: rows["height_mm"].to_numpy() for lamp, rows in table.groupby("lamp")
    }
    numbers, report = compare(heights["A"], heights["B"], cfg.TEST)

    comparison_path = eval(P.RESULTS.COMPARISON)
    sio.save(numbers, comparison_path, symlink_from_cwd=True)
    sio.save(report, eval(P.RESULTS.TEST_REPORT), symlink_from_cwd=True)
    fig = plot_comparison(heights, numbers, cfg.FIGURE)
    sio.save(fig, eval(P.FIGURES.COMPARISON_PLOT), symlink_from_cwd=True)
    logger.info(report["formatted"])

    if no_claims:
        logger.info("--no-claims: nothing registered (run again with a claim store)")
        return 0
    workspace = eval(P.PAPER.WORKSPACE)
    claims = [claim_entry(entry, numbers, comparison_path) for entry in cfg.CLAIMS]
    result = sw.claim.add_many(workspace, claims)
    if not result.get("success"):
        raise RuntimeError(f"not every number was registered: {result}")
    rendered = sw.claim.render(workspace)
    if not rendered.get("success"):
        raise RuntimeError(f"rendering the \\vclaim values failed: {rendered}")
    return 0


if __name__ == "__main__":
    main()

# EOF
