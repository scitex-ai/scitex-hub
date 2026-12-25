"""A step may name what it made; the tag then shows that instead of its title."""

import pytest

from apps.infra.llm_app.assistant.actions import ActionResult
from apps.infra.llm_app.assistant.step_events import _step_events, step_title


@pytest.mark.parametrize(
    "data, title",
    [
        ({"step_title": "2026 年の振り返り"}, "2026 年の振り返り"),
        ({"ok": True, "data": {"step_title": "熱海市の\n経済構造"}}, "熱海市の 経済構造"),
        ({"step_title": "", "data": {"step_title": "Inner"}}, "Inner"),
        ({"step_title": 5}, ""),
        ({"data": ["step_title"]}, ""),
        ({}, ""),
    ],
)
def test_the_title_is_read_where_an_operation_puts_it(data, title):
    # Arrange
    result = data
    # Act
    found = step_title(result)
    # Assert
    assert found == title


def test_a_long_title_is_cut():
    # Arrange
    data = {"step_title": "a" * 500}
    # Act
    title = step_title(data)
    # Assert
    assert len(title) == 80


@pytest.mark.parametrize("data, sent", [({"step_title": "Atami"}, "Atami"), ({}, None)])
def test_the_pane_is_told_the_title_at_the_end(data, sent):
    # Arrange
    result = ActionResult({"ok": True, **data})
    # Act
    end = next(_step_events("Build", result, "ok", 10))
    # Assert
    assert end.get("title") == sent


def test_the_page_a_step_opens_carries_the_same_title():
    # Arrange
    result = ActionResult({"ok": True, "step_title": "Atami"}, open_url="/apps/seri/")
    # Act
    opened = list(_step_events("Build", result, "ok", 10))[-1]
    # Assert
    assert (opened["type"], opened["label"]) == ("open", "Atami")
