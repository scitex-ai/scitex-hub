#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stats API endpoint definitions (API contract v1, served from scitex-stats)."""


def _p(name, type_, required, desc):
    return {"name": name, "type": type_, "required": required, "desc": desc}


_DATA = _p("data", "array", False, "Numbers: the (first) sample")
_DATA2 = _p("data2", "array", False, "Numbers: the second sample")

STATS_CATEGORY = {
    "name": "Stats API",
    "description": (
        "Statistical tests, descriptive statistics, effect sizes, power analysis "
        "and multiple-comparison correction on inline data (scitex-stats). "
        "Anonymous calls are allowed under strict rate limits; send "
        "'Authorization: Bearer <key>' for higher limits. Errors are "
        "application/problem+json."
    ),
    "base_path": "/api/v1/stats",
    "auth_required": False,
    "endpoints": [
        {
            "method": "GET",
            "path": "/tests",
            "name": "List Tests",
            "description": "Tests this host runs: id, aliases, description, input fields.",
            "params": [
                _p("limit", "integer", False, "Page size (default 50, max 100)"),
                _p("cursor", "string", False, "Cursor from the previous page"),
            ],
        },
        {
            "method": "POST",
            "path": "/tests/{test_id}/run",
            "name": "Run Test",
            "description": (
                "Run one test (e.g. ttest_ind, ttest_rel, anova, mannwhitneyu, "
                "kruskal, chi2; GET /tests lists all) on inline data. Returns statistic, p-value, "
                "effect size, descriptives and a provenance receipt."
            ),
            "params": [
                _DATA,
                _DATA2,
                _p("groups", "array", False, "One number array per group"),
                _p(
                    "alternative", "string", False, "two_sided (default), greater, less"
                ),
                _p("popmean", "number", False, "Hypothesised mean (ttest_1samp)"),
                _p("group_names", "array", False, "Labels, one per group"),
            ],
        },
        {
            "method": "POST",
            "path": "/tests/recommend",
            "name": "Recommend Test",
            "description": "Recommend a test from data (groups) or from a design description.",
            "params": [
                _p("groups", "array", False, "Data form: one number array per group"),
                _p("n_groups", "integer", False, "Design form: number of groups"),
                _p(
                    "outcome_type",
                    "string",
                    False,
                    "continuous, ordinal, binary, categorical",
                ),
                _p("paired", "boolean", False, "Design form: explicitly paired"),
            ],
        },
        {
            "method": "POST",
            "path": "/descriptives/run",
            "name": "Descriptive Statistics",
            "description": "Count, mean, SD, quartiles, skewness and kurtosis of one sample.",
            "params": [
                _p("data", "array", True, "Numbers: the sample"),
                _p("statistics", "array", False, "Subset of statistics (default all)"),
            ],
        },
        {
            "method": "POST",
            "path": "/effect-sizes/run",
            "name": "Effect Size",
            "description": "Effect size of data versus data2, with interpretation and 95% CI.",
            "params": [
                _p("data", "array", True, "Numbers: the first group"),
                _p("data2", "array", True, "Numbers: the second group"),
                _p("measure", "string", False, "cohens_d (default), hedges_g, glass_delta, cliffs_delta"),
            ],
        },
        {
            "method": "POST",
            "path": "/power-analyses/run",
            "name": "Power Analysis",
            "description": "Statistical power (given n) or the required sample size.",
            "params": [
                _p("effect_size", "number", True, "Cohen's d, f, r or w"),
                _p("test_type", "string", False, "ttest (default), anova, correlation, chi2"),
                _p("alpha", "number", False, "Significance level (default 0.05)"),
                _p("power", "number", False, "Target power (default 0.8)"),
                _p("n", "integer", False, "Sample size per group; omit to solve"),
            ],
        },
        {
            "method": "POST",
            "path": "/corrections/run",
            "name": "Multiple Comparison Correction",
            "description": "Correct p-values (bonferroni, holm, sidak, fdr_bh, fdr_by).",
            "params": [
                _p("pvalues", "array", True, "Raw p-values in [0, 1]"),
                _p("method", "string", False, "Correction (default fdr_bh)"),
                _p("alpha", "number", False, "Significance level (default 0.05)"),
            ],
        },
    ],
}

# EOF
