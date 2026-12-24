"""Words the browser code shows (file menu, ends of steps) come with their Japanese."""

import re
from pathlib import Path

import pytest
from django.utils import translation

from apps.infra.llm_app.assistant.reply_check import _STEP_LINE
from apps.infra.project_app.templatetags import page_words as pw

SHARED = Path(__file__).resolve().parents[3] / "static/shared/ts/components"
MENU = SHARED / "workspace-files-tree/_handlers/ContextMenuItems.ts"
STEPS = SHARED / "_global-ai-chat/tool-tags.ts"
QUESTION = SHARED / "ui-action/question.ts"
VIEWER = SHARED / "workspace-viewer"

#: The Japanese comes from the catalogs, and nobody else may have compiled them yet.
pytestmark = pytest.mark.usefixtures("compiled_catalogs")


def test_every_word_of_the_file_menu_is_listed():
    # Arrange
    source = MENU.read_text(encoding="utf-8")
    # Act
    used = set(re.findall(r'word\("([^"]+)"\)', source))
    # Assert
    assert used == set(pw.FILE_MENU)


def test_every_word_of_the_file_viewer_is_listed():
    # Arrange
    source = "".join(file.read_text(encoding="utf-8") for file in VIEWER.glob("*.ts"))
    calls = re.findall(r"\bword\(((?:[^()]|\([^()]*\))*)\)", source)
    # Act
    used = {text for call in calls for text in re.findall(r'"([^"]+)"', call)}
    # Assert
    assert used == {*pw.FILE_VIEWER, "Viewer", "Editor", "Download"}


def test_every_end_of_a_step_is_listed():
    # Arrange
    source = STEPS.read_text(encoding="utf-8")
    table = source.split("STEP_STATUS_TEXT", 1)[1].split("};", 1)[0]
    # Act
    used = set(re.findall(r': "([^"]+)"', table))
    # Assert
    assert used == set(pw.STEP_ENDS)


def test_every_text_of_the_question_before_a_step_is_listed():
    # Arrange
    source = QUESTION.read_text(encoding="utf-8")
    # Act
    shown = set(re.findall(r'"([A-Z(][^"]*[a-z][^"]*)"', source))
    # Assert
    assert shown == set(pw.STEP_QUESTION)


@pytest.mark.parametrize(
    "word",
    [
        *pw.FILE_MENU,
        *pw.FILE_VIEWER,
        "Viewer",
        "Editor",
        *pw.STEP_ENDS,
        *pw.STEP_QUESTION,
    ],
)
def test_the_word_reads_in_japanese(word):
    # Arrange
    with translation.override("ja"):
        # Act
        shown = pw.page_words().get(word, "")
    # Assert
    assert any(ord(letter) > 0x3000 for letter in shown)


def test_an_english_page_carries_no_words():
    # Arrange
    with translation.override("en"):
        # Act
        words = pw.page_words()
    # Assert
    assert words == {}


@pytest.mark.parametrize("language", ["en", "ja"])
@pytest.mark.parametrize("end", pw.STEP_ENDS)
def test_a_step_line_written_by_the_ai_is_known_in_both_languages(end, language):
    # Arrange
    with translation.override(language):
        shown = pw.page_words().get(end, end)
    # Act
    found = _STEP_LINE.search(f"記事を直す · {shown} 4.4 s")
    # Assert
    assert found is not None
