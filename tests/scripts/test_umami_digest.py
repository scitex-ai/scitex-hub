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
    FUNNEL_EVENTS,
    DigestError,
    Stage,
    biggest_drop,
    build_sql,
    failure_note,
    format_digest,
    main,
    parse_stage,
    quote,
    stage_predicate,
    step_label,
    write_report,
)

REAL_COUNTS = (202, 7, 1, 1, 1, 0, 0, 0)


def _step(label, n):
    return {"label": label, "sessions": n}


def _metrics(funnel_counts=REAL_COUNTS):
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
        "funnel": [
            _funnel_entry(st, n) for st, n in zip(DEFAULT_FUNNEL, funnel_counts)
        ],
    }


def _funnel_entry(step, n):
    entry = _step(step_label(step), n)
    if len(step) > 1:
        entry["branches"] = [_step(stage.label, n) for stage in step]
    return entry


def _empty_metrics():
    empty = _metrics(funnel_counts=(0,) * len(DEFAULT_FUNNEL))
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


# --- funnel events (one list, in hub order) --------------------------------


def test_funnel_events_list_the_hub_events_in_funnel_order():
    # Arrange
    expected = (
        "signup_completed",
        "email_verified",
        "project_created",
        "first_compile",
        "live_paper_opened",
        "api_key_created",
        "credit_purchase_started",
    )
    # Act
    events = FUNNEL_EVENTS
    # Assert
    assert events == expected


def test_default_funnel_covers_every_funnel_event_once():
    # Arrange
    event_values = [
        v
        for step in DEFAULT_FUNNEL
        for st in step
        if st.kind == "event"
        for v in st.values
    ]
    # Act
    covered = [e for e in FUNNEL_EVENTS if event_values.count(e) == 1]
    # Assert
    assert covered == list(FUNNEL_EVENTS)


def test_default_funnel_starts_at_landing_then_signup_page():
    # Arrange
    first_two = DEFAULT_FUNNEL[:2]
    # Act
    labels = [step_label(s) for s in first_two]
    # Assert
    assert labels == ["landing", "signup page"]


def test_default_funnel_ends_with_api_key_or_credit_branch():
    # Arrange
    last = DEFAULT_FUNNEL[-1]
    # Act
    labels = [st.label for st in last]
    # Assert
    assert labels == ["api_key_created", "credit_purchase_started"]


def _hub_funnel_constants():
    """The hub's own funnel-event constants module, once it exists on this branch."""
    root = Path(__file__).resolve().parents[2]
    hits = []
    for path in (root / "apps").rglob("*.py"):
        if "funnel" not in path.name:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "credit_purchase_started" in text and "signup_completed" in text:
            hits.append(path)
    return hits


@pytest.mark.skipif(
    not _hub_funnel_constants(),
    reason="hub funnel-event constants module not on this branch yet",
)
def test_funnel_events_match_the_hub_constants_module_when_present():
    # Arrange
    import ast

    modules = _hub_funnel_constants()
    # Act
    found = set()
    for mod in modules:
        for node in ast.walk(ast.parse(mod.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value in FUNNEL_EVENTS:
                    found.add(node.value)
    # Assert
    assert set(FUNNEL_EVENTS) <= found


def test_build_sql_reports_each_branch_of_a_branch_step():
    # Arrange
    sql = build_sql(24, 0, DEFAULT_FUNNEL)
    # Act
    has_branches = "'branches'" in sql
    # Assert
    assert has_branches and "'credit_purchase_started'" in sql


def test_build_sql_selects_only_aggregates():
    # Arrange
    sql = build_sql(24, 0, DEFAULT_FUNNEL).lower()
    # Act
    final_select = sql.rsplit("select json_build_object(", 1)[1]
    # Assert
    assert "session_id," not in final_select and "ip" not in final_select.split()


def test_digest_funnel_line_shows_every_step_and_both_branches(digest_lines):
    # Arrange
    expected = (
        "Funnel (human sessions): landing 202 -> signup page 7 -> signup_completed 1"
        " -> email_verified 1 -> project_created 1 -> first_compile 0"
        " -> live_paper_opened 0 -> api_key_created 0 / credit_purchase_started 0"
    )
    # Act
    line = digest_lines[-2]
    # Assert
    assert line == expected


def test_biggest_drop_covers_late_funnel_steps():
    # Arrange
    funnel = [
        _step("landing", 100),
        _step("signup page", 90),
        _step("first_compile", 1),
    ]
    # Act
    drop = biggest_drop(funnel)
    # Assert
    assert (drop["from"], drop["to"]) == ("signup page", "first_compile")


def test_biggest_drop_names_a_branch_step_by_its_joined_label():
    # Arrange
    metrics = _metrics(funnel_counts=(10, 10, 10, 10, 10, 10, 10, 1))
    # Act
    drop = biggest_drop(metrics["funnel"])
    # Assert
    assert drop["to"] == "api_key_created / credit_purchase_started"


# --- report file and failure note ------------------------------------------


def test_write_report_writes_dated_markdown_with_the_digest(tmp_path):
    # Arrange
    import datetime as dt

    day = dt.date(2026, 12, 15)
    # Act
    path = write_report(tmp_path / "umami-digest", "line one\nline two", day)
    # Assert
    assert path.name == "2026-12-15.md" and "line two" in path.read_text()


def test_write_report_leaves_no_temporary_file_behind(tmp_path):
    # Arrange
    import datetime as dt

    day = dt.date(2026, 12, 15)
    # Act
    path = write_report(tmp_path / "umami-digest", "x", day)
    # Assert
    assert [p.name for p in path.parent.iterdir()] == ["2026-12-15.md"]


def test_write_report_replaces_an_earlier_file_for_the_same_day(tmp_path):
    # Arrange
    import datetime as dt

    day = dt.date(2026, 12, 15)
    write_report(tmp_path, "old", day)
    # Act
    path = write_report(tmp_path, "new", day)
    # Assert
    assert "new" in path.read_text() and "old" not in path.read_text()


@pytest.mark.parametrize(
    "stderr",
    [
        'psql: error: FATAL:  role "umami_digest" does not exist',
        "ywatanabe@192.168.11.133: Permission denied (publickey).",
        "Warning: Identity file /home/x/.ssh/id_umami_digest not accessible: No such file or directory.",
        "Can't open user config file /home/x/.config/umami-digest/ssh_config: No such file or directory",
        'FATAL:  password authentication failed for user "umami_digest"',
    ],
)
def test_failure_note_while_role_missing_says_waiting_for_read_only_role(stderr):
    # Arrange
    err = DigestError(stderr)
    # Act
    note = failure_note(err)
    # Assert
    assert "waiting for read-only role" in note


def test_failure_note_for_other_errors_keeps_one_short_line():
    # Arrange
    err = DigestError("ERROR: relation x\nsecond line" + "y" * 500)
    # Act
    note = failure_note(err)
    # Assert
    assert "waiting" not in note and "second line" not in note and len(note) < 300


def test_failure_note_never_echoes_a_password_assignment():
    # Arrange
    err = DigestError("could not connect: host=db password=hunter2 user=u")
    # Act
    note = failure_note(err)
    # Assert
    assert "hunter2" not in note


def test_main_with_out_dir_on_failure_writes_note_and_exits_non_zero(tmp_path):
    # Arrange
    import datetime as dt

    missing_cfg = tmp_path / "absent_ssh_config"
    argv = [
        "--ssh-config",
        str(missing_cfg),
        "--ssh-host",
        "umami-digest",
        "--out-dir",
        str(tmp_path / "out"),
        "--timeout",
        "5",
    ]
    # Act
    code = main(argv)
    # Assert
    note = (tmp_path / "out" / f"{dt.date.today():%Y-%m-%d}.md").read_text()
    assert code != 0 and "waiting for read-only role" in note


def test_biggest_drop_ignores_steps_with_too_few_sessions_to_judge():
    # Arrange
    funnel = [
        _step("landing", 200),
        _step("signup page", 7),
        _step("signup_completed", 2),
        _step("first_compile", 0),
    ]
    # Act
    drop = biggest_drop(funnel)
    # Assert
    assert (drop["from"], drop["to"]) == ("landing", "signup page")


def test_biggest_drop_falls_back_to_small_steps_when_none_is_large_enough():
    # Arrange
    funnel = [_step("a", 3), _step("b", 2), _step("c", 0)]
    # Act
    drop = biggest_drop(funnel)
    # Assert
    assert (drop["from"], drop["to"]) == ("b", "c")
