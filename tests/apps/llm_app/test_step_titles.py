"""Steps of the pane are called something a person understands, in their language."""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.infra.llm_app.assistant.step_titles import HUB_TITLES, shown_title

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
