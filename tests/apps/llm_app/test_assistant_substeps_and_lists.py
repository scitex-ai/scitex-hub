"""A composite step's sub-steps reach the pane; long lists in a tool result are
summarised (first and newest items, with a count), within the budget of the
destination that reads them.

SERI 2026-12-17: the build ran find -> register -> read -> figures -> write
under one tag, and a 13-month indicator series lost its newest months.
"""

import json

import pytest

from apps.infra.llm_app.assistant.actions import ActionResult, compact_json
from apps.infra.llm_app.assistant.destinations import _entry
from apps.infra.llm_app.assistant.step_events import _step_events, substeps


def _series(months: int) -> dict:
    return {
        "ok": True,
        "series": [
            {
                "month": f"2026-{m:02d}" if m <= 12 else "2027-01",
                "value": 100 + m,
                "note": "x" * 150,
            }
            for m in range(1, months + 1)
        ],
    }


def test_the_tool_end_event_carries_the_cleaned_sub_steps():
    # Arrange
    result = ActionResult(
        {
            "ok": True,
            "steps": [
                {"label": "find", "seconds": 0.42, "status": "ok"},
                {"label": "  register\n  ", "seconds": 1, "status": "ok"},
                {"label": "read", "status": "bogus"},
                {"label": "", "seconds": 3},
                "not a step",
                {"label": "write", "seconds": -2, "status": "failed"},
            ],
        }
    )

    # Act
    events = list(_step_events("Build", result, "ok", 2500))

    # Assert
    assert events[0]["steps"] == [
        {"label": "find", "seconds": 0.4, "status": "ok"},
        {"label": "register", "seconds": 1.0, "status": "ok"},
        {"label": "read"},
        {"label": "write", "seconds": 0.0, "status": "failed"},
    ]


def test_the_steps_of_an_app_operation_body_reach_the_tool_end_event():
    # Arrange: the shape app_operations gives a REST operation's result
    # (SERI's rebuild on dev, 2026-12-17: its steps sat under "data").
    result = ActionResult(
        {
            "ok": True,
            "status": 200,
            "data": {
                "article": "a-1",
                "steps": [
                    {"label": "公開統計を探す", "seconds": 2.6, "status": "ok"},
                    {"label": "図を作る", "seconds": 5.1, "status": "ok"},
                ],
            },
        }
    )

    # Act
    events = list(_step_events("記事を最新の数値で作り直す", result, "ok", 16400))

    # Assert
    assert events[0]["steps"] == [
        {"label": "公開統計を探す", "seconds": 2.6, "status": "ok"},
        {"label": "図を作る", "seconds": 5.1, "status": "ok"},
    ]


def test_a_result_without_steps_has_none():
    # Arrange
    results = ({"ok": True}, {"steps": "x"}, None)

    # Act
    found = [substeps(r) for r in results]

    # Assert
    assert found == [[], [], []]


def test_a_long_list_keeps_its_first_and_newest_items_with_a_count():
    # Arrange
    payload = _series(13)

    # Act
    small = json.loads(compact_json(payload, 1200))["series"]

    # Assert
    marker = [s for s in small if isinstance(s, str)]
    months = [s["month"] for s in small if isinstance(s, dict)]
    assert (
        len(marker),
        "items not shown" in marker[0],
        months[0],
        months[-1],
        len(months) < 13,
    ) == (1, True, "2026-01", "2027-01", True)


def test_a_large_context_destination_reads_the_whole_series():
    # Arrange
    large = _entry(
        {
            "label": "Big",
            "provider": "P",
            "model": "m",
            "api_base": "http://x/v1",
            "context_tokens": 131072,
        }
    )
    small = _entry(
        {"label": "Small", "provider": "P", "model": "m", "api_base": "http://x/v1"}
    )
    result = ActionResult(_series(13))

    # Act
    big_text = result.for_model(large.result_budget())
    small_text = result.for_model(small.result_budget())

    # Assert
    big_months = [s["month"] for s in json.loads(big_text)["series"]]
    assert (
        large.result_budget(),
        small.result_budget(),
        len(big_months),
        big_months[-1],
        "items not shown" in small_text,
    ) == (32000, None, 13, "2027-01", True)


def _seri_like_result() -> dict:
    """A SERI first-draft result: a sentence in words over a long detail."""
    return {
        "ok": True,
        "in_words": "下書きを作りました。資料 3 件のうち 1 件は表が読めず、項目 4 つを空けています。",
        "items": [{"title": f"項目 {i}", "text": "x" * 300} for i in range(12)],
    }


def test_a_short_top_level_text_stays_whole_while_the_detail_is_cut():
    # Arrange
    payload = _seri_like_result()

    # Act
    small = json.loads(compact_json(payload, 2400))

    # Assert
    assert small["in_words"] == payload["in_words"]


def test_the_last_resort_cut_still_carries_the_text_in_words():
    # Arrange
    payload = _seri_like_result()

    # Act
    tiny = json.loads(compact_json(payload, 200))

    # Assert
    assert (tiny.get("truncated"), tiny.get("in_words")) == (True, payload["in_words"])


@pytest.mark.parametrize("budget", [200, 400, 900])
def test_a_cut_result_stays_within_its_budget(budget):
    # Arrange
    payload = _seri_like_result()

    # Act
    text = compact_json(payload, budget)

    # Assert
    assert len(text) <= budget
