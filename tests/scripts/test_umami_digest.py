#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The daily Umami digest: funnel drop detection, text shape, and SQL safety.

The formatter and drop finder are pure functions over the JSON the SQL returns, so
they are tested on real-shaped metric dicts. The SQL builder is tested for literal
escaping and input validation; running it needs a live Umami database.
"""

import argparse
import sys
from pathlib import Path

import pytest

MAINTENANCE_DIR = Path(__file__).resolve().parents[2] / "scripts" / "maintenance"
sys.path.insert(0, str(MAINTENANCE_DIR))

from umami_digest import (  # noqa: E402
    DEFAULT_FUNNEL,
    Stage,
    biggest_drop,
    build_sql,
    format_digest,
    parse_stage,
    quote,
    stage_predicate,
)


def _metrics(funnel_counts=(202, 7, 1, 1)):
    labels = [s.label for s in DEFAULT_FUNNEL]
    return {
        "visitors_all": 2_707,
        "visitors_human": 871,
        "pageviews": 3_568,
        "visits_human": 912,
        "bounces_human": 821,
        "direct_visits_human": 860,
        "top_pages": [["/landing/", 202], ["/apps/home/", 31], ["/auth/login/", 21]],
        "top_entry": [["/landing/", 209]],
        "top_exit": [["/landing/", 196]],
        "referrers": [["bing.com", 33], ["b-nest.jp", 10]],
        "devices": [["laptop", 832], ["mobile", 27], ["desktop", 12]],
        "funnel": [{"label": l, "sessions": n} for l, n in zip(labels, funnel_counts)],
    }


def _empty_metrics():
    empty = _metrics(funnel_counts=(0, 0, 0, 0))
    empty.update(
        visits_human=0, bounces_human=0, top_entry=[], top_exit=[], referrers=[]
    )
    return empty


@pytest.fixture
def digest_lines():
    baseline = dict(_metrics(), visitors_human=7 * 800)
    return format_digest(_metrics(), baseline, "scitex.ai", 24).splitlines()


def test_biggest_drop_on_real_funnel_returns_landing_to_signup():
    # Arrange
    funnel = _metrics()["funnel"]
    # Act
    drop = biggest_drop(funnel)
    # Assert
    assert drop == {
        "from": "landing",
        "to": "signup page",
        "rate": pytest.approx(7 / 202),
        "lost": 195,
    }


def test_biggest_drop_with_equal_rates_prefers_most_lost():
    # Arrange
    funnel = [
        {"label": "a", "sessions": 100},
        {"label": "b", "sessions": 50},
        {"label": "c", "sessions": 25},
    ]
    # Act
    drop = biggest_drop(funnel)
    # Assert
    assert drop["to"] == "b"


def test_biggest_drop_without_first_step_traffic_returns_none():
    # Arrange
    funnel = [{"label": "a", "sessions": 0}, {"label": "b", "sessions": 0}]
    # Act
    drop = biggest_drop(funnel)
    # Assert
    assert drop is None


def test_biggest_drop_skips_steps_after_an_empty_step():
    # Arrange
    funnel = [
        {"label": "a", "sessions": 10},
        {"label": "b", "sessions": 0},
        {"label": "c", "sessions": 0},
    ]
    # Act
    drop = biggest_drop(funnel)
    # Assert
    assert drop == {"from": "a", "to": "b", "rate": 0.0, "lost": 10}


def test_digest_line_count_stays_within_five_to_eight(digest_lines):
    # Arrange
    allowed = range(5, 9)
    # Act
    n = len(digest_lines)
    # Assert
    assert n in allowed


def test_digest_visitor_line_reports_humans_trend_and_bounce(digest_lines):
    # Arrange
    expected = "871 likely human (prev 7-window avg 800, +9%)"
    # Act
    line = digest_lines[1]
    # Assert
    assert expected in line and "bounce 90%" in line


def test_digest_last_line_names_the_biggest_drop(digest_lines):
    # Arrange
    expected = "Biggest drop: landing -> signup page (3% continue, 195 lost)"
    # Act
    line = digest_lines[-1]
    # Assert
    assert line == expected


def test_digest_without_traffic_reports_drop_as_not_available():
    # Arrange
    metrics = _empty_metrics()
    # Act
    text = format_digest(metrics, None, "scitex.ai", 24)
    # Assert
    assert text.splitlines()[-1].startswith("Biggest drop: n/a")


def test_digest_without_visits_reports_bounce_as_not_available():
    # Arrange
    metrics = _empty_metrics()
    # Act
    text = format_digest(metrics, None, "scitex.ai", 24)
    # Assert
    assert "bounce n/a" in text


def test_quote_doubles_single_quotes():
    # Arrange
    value = "it's"
    # Act
    literal = quote(value)
    # Assert
    assert literal == "'it''s'"


def test_quote_with_nul_byte_raises_value_error():
    # Arrange
    value = "a\x00b"
    # Act
    # Assert
    with pytest.raises(ValueError):
        quote(value)


def test_prefix_stage_escapes_like_wildcards():
    # Arrange
    stage = Stage("x", "prefix", ("/a_b%",))
    # Act
    pred = stage_predicate(stage)
    # Assert
    assert pred == "(url_path like '/a\\_b\\%%' escape '\\')"


def test_parse_stage_with_event_spec_returns_stage():
    # Arrange
    spec = "api key=event:api_key_create"
    # Act
    stage = parse_stage(spec)
    # Assert
    assert stage == Stage("api key", "event", ("api_key_create",))


def test_parse_stage_with_pipe_values_returns_all_values():
    # Arrange
    spec = "home=path:/|/landing/"
    # Act
    stage = parse_stage(spec)
    # Assert
    assert stage.values == ("/", "/landing/")


@pytest.mark.parametrize("spec", ["nolabel", "x=weird:y", "x=event:"])
def test_parse_stage_with_bad_spec_raises(spec):
    # Arrange
    bad = spec
    # Act
    # Assert
    with pytest.raises(argparse.ArgumentTypeError):
        parse_stage(bad)


def test_build_sql_contains_no_write_statements():
    # Arrange
    verbs = ("insert ", "update ", "delete ", "drop ", "alter ", "create ")
    # Act
    sql = build_sql(24, 0, DEFAULT_FUNNEL).lower()
    # Assert
    assert [v for v in verbs if v in sql] == []


def test_build_sql_with_injected_country_raises():
    # Arrange
    countries = ("SG'; --",)
    # Act
    # Assert
    with pytest.raises(ValueError):
        build_sql(24, 0, DEFAULT_FUNNEL, exclude_countries=countries)


def test_build_sql_with_bad_website_id_raises():
    # Arrange
    website_id = "not-a-uuid"
    # Act
    # Assert
    with pytest.raises(ValueError):
        build_sql(24, 0, DEFAULT_FUNNEL, website_id=website_id)
