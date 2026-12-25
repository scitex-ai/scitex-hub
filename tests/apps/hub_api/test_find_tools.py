"""The search finds the right tool for what a person says, in Japanese and English.

``find_tools_requests.json`` holds 80 everyday requests with the tools that would
do (none, where nothing here does it). The first 40 were written before the
search, half of them by somebody who knew no tool; the last 40, with the words an
AI would search with (``want``), by such a person after the word lists were
finished. ``find_tools_catalogue.json`` is the list of tools of a real deployment.
"""

import json
from pathlib import Path

import pytest

from apps.infra.hub_api import find_tools, tool_facts
from apps.infra.hub_api.find_tools import Tool

HERE = Path(__file__).parent
ROWS = json.loads((HERE / "find_tools_catalogue.json").read_text())
REQUESTS = json.loads((HERE / "find_tools_requests.json").read_text())
FIRST, LATER = REQUESTS[:40], REQUESTS[40:]


def _tool(row: dict) -> Tool:
    if "operation" in row:
        facts = tool_facts.of(
            row["operation"],
            access=row["access"],
            compute_cost=row["cost"],
            project_scoped=row["project"],
        )
    else:
        facts = tool_facts.of_workspace_tool(row["name"], changes=row["changes"])
    return Tool(
        name=row["name"],
        title=row["title"],
        description=row["description"],
        parameters={"type": "object", "required": row.get("required", [])},
        facts=facts,
        plain=tool_facts.PLAIN.get(row.get("operation") or row["name"], ""),
    )


@pytest.fixture(scope="module")
def tools():
    return [_tool(row) for row in ROWS]


def _among_five(tools, requests, key="text") -> tuple[int, int, list]:
    """``(found, asked, missed)`` of the requests one of *tools* can do."""
    known = {tool.name for tool in tools}
    asked = [r for r in requests if known & set(r["right"])]
    missed = [
        r[key]
        for r in asked
        if not {t.name for _s, t in find_tools.ranked(r[key], tools)[:5]}
        & set(r["right"])
    ]
    return len(asked) - len(missed), len(asked), missed


def test_the_first_requests_find_their_tool(tools):
    # Arrange
    least = 34
    # Act
    found, asked, missed = _among_five(tools, FIRST)
    # Assert
    assert (asked, found >= least) == (37, True), missed


def test_requests_nobody_had_seen_find_their_tool(tools):
    # Arrange
    least = 34
    # Act
    found, asked, missed = _among_five(tools, LATER)
    # Assert
    assert (asked, found >= least) == (37, True), missed


def test_the_words_an_ai_searches_with_find_their_tool(tools):
    # Arrange
    least = 36
    # Act
    found, asked, missed = _among_five(tools, LATER, key="want")
    # Assert
    assert (asked, found >= least) == (37, True), missed


@pytest.mark.parametrize("request_", FIRST[:20], ids=lambda r: r["text"][:20])
def test_an_answer_holds_at_most_eight_tools(tools, request_):
    # Arrange
    want = request_["text"]
    # Act
    found = find_tools.best(want, tools)
    # Assert
    assert find_tools.LEAST <= len(found) <= find_tools.MOST


def test_a_tool_with_two_names_is_found_once(tools):
    # Arrange
    names = {"plt_plt_bar", "figrecipe_plt_bar"}
    # Act
    found = [t.name for _s, t in find_tools.ranked("bar chart", tools)]
    # Assert
    assert [n for n in found if n in names] == ["figrecipe_plt_bar"]


@pytest.mark.parametrize(
    "second, own",
    [
        ("plt_plt_bar", "figrecipe_plt_bar"),
        ("plt_bar", "figrecipe_plt_bar"),
        ("plt_stx_line", "figrecipe_fr_line"),
        ("plt_fr_line", "figrecipe_fr_line"),
        ("plt_diagram_create", "figrecipe_diagram_create"),
    ],
)
def test_every_second_name_of_a_figure_tool_is_known(second, own):
    # Arrange
    pool = [Tool(name, name, "") for name in (second, own)]
    # Act
    kept = find_tools.once(pool)
    # Assert
    assert [tool.name for tool in kept] == [own]


def test_the_second_name_counts_where_there_is_no_other(tools):
    # Arrange
    only = [tool for tool in tools if tool.name == "plt_plt_bar"]
    # Act
    found = find_tools.best("bar chart", only)
    # Assert
    assert [t.name for t in found] == ["plt_plt_bar"]


def test_a_tool_is_found_by_its_exact_name(tools):
    # Arrange
    name = "scholar_papers_list"
    # Act
    found = find_tools.best(name, tools)
    # Assert
    assert [t.name for t in found] == [name]


def test_words_that_fit_nothing_get_the_subjects_instead(tools):
    # Arrange
    want = "zzzz qqqq"
    # Act
    said = find_tools.answer(want, tools, use="")
    # Assert
    assert (said["tools"], "statistic" in said["note"]) == ([], True)


@pytest.mark.parametrize("want", ["文献を探す", "search the literature"])
def test_a_tool_is_not_found_by_what_it_does_alone(tools, want):
    # Arrange
    others = [t for t in tools if t.name in ("hub_users_list", "hub_files_list")]
    # Act
    found = find_tools.best(want, others)
    # Assert
    assert found == []


def test_an_empty_search_is_refused(tools):
    # Arrange
    want = "  "
    # Act
    said = find_tools.answer(want, tools, use="")
    # Assert
    assert said["ok"] is False


def test_a_long_answer_names_the_tools_that_did_not_fit():
    # Arrange
    schema = {"type": "object", "properties": {"a": {"description": "x" * 9_000}}}
    many = [Tool(f"box_{i}", "Box plot", "Box plot.", schema) for i in range(4)]
    # Act
    said = find_tools.answer("box plot", many, use="")
    # Assert
    assert (len(said["tools"]), len(said["also"])) == (1, 3)


def test_the_same_question_has_the_same_answer(tools):
    # Arrange
    want = "compare two groups"
    # Act
    answers = [find_tools.answer(want, tools, use="") for _ in range(2)]
    # Assert
    assert answers[0] == answers[1]


# EOF
