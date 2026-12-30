"""Steps of the pane are called something a person understands, in their language."""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.infra.llm_app.assistant.container_operations import DEFAULT_GROUPS
from apps.infra.llm_app.assistant.step_titles import HUB_TITLES, shown_title
from apps.infra.llm_app.assistant.turn_texts import confirm_wait_note

HUB_API = Path(__file__).resolve().parents[3] / "apps/infra/hub_api"


def _declared():
    """Ids of the Hub's operations on projects and files, from their source."""
    for file in HUB_API.glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            words = [a.value for a in node.args[:3] if isinstance(a, ast.Constant)]
            if len(words) == 3 and words[0] == "hub" and words[1] in ("projects", "files"):
                yield ".".join(words)


def test_every_hub_operation_on_projects_and_files_has_a_plain_title():
    # Arrange
    declared = set(_declared())
    # Act
    without = declared - set(HUB_TITLES)
    # Assert
    assert (len(declared) > 10, without) == (True, set())


@pytest.mark.parametrize("operation", sorted(HUB_TITLES))
def test_the_title_reads_in_japanese(operation):
    # Arrange
    action = SimpleNamespace(operation=operation, title="technical")
    # Act
    title = shown_title(action, "ja")
    # Assert
    assert any(ord(letter) > 0x3000 for letter in title)


def test_an_apps_own_title_stays():
    # Arrange
    action = SimpleNamespace(operation="seri.articles.write", title="記事を書く")
    # Act
    title = shown_title(action, "en")
    # Assert
    assert title == "記事を書く"


def _tool(name, package, *, needs_edit=True):
    return SimpleNamespace(
        operation="",
        name=name,
        title=name,
        package=package,
        needs_edit=needs_edit,
        container=package != "skills",
    )


@pytest.mark.parametrize("group", [g for g in DEFAULT_GROUPS if g != "introspect"])
def test_a_scitex_tool_is_not_shown_by_its_technical_name(group):
    # Arrange
    action = _tool(f"{group}_do", group)
    # Act
    title = shown_title(action, "ja")
    # Assert
    assert any(ord(letter) > 0x3000 for letter in title)


@pytest.mark.parametrize(
    "action, title",
    [
        (_tool("skill_read", "skills", needs_edit=False), "使い方を読む"),
        (_tool("figrecipe_plt_line", "figrecipe"), "図を描く"),
        (_tool("figrecipe_plt_list", "figrecipe", needs_edit=False), "調べる"),
    ],
)
def test_the_name_says_what_the_tool_does(action, title):
    # Arrange
    # Act
    shown = shown_title(action, "ja")
    # Assert
    assert shown == title


def test_the_model_calls_the_button_by_its_text():
    # Arrange
    # Act
    note = confirm_wait_note("ja")
    # Assert
    assert "“実行する：”" in note
