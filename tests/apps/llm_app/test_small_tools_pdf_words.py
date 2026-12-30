"""What the chat says when a PDF could not be made."""

import pytest
from django.utils import translation

from apps.infra.llm_app.assistant.small_tools import words


@pytest.mark.parametrize(
    "reason",
    [
        "PDFs cannot be made at the moment. This is our fault, not your text's. Your "
        "files are unchanged; try again in a few minutes, and contact support",
        "Many people are making PDFs right now. Your turn did not come in time.",
    ],
)
def test_a_busy_server_is_not_told_as_an_error_of_the_text(reason):
    """Said in English and cut off in the middle on dev, 2026-12-25."""
    # Arrange
    # Act
    with translation.override("ja"):
        said = words.pdf_failed(reason)
    # Assert
    assert ("文章のせいではありません" in said, "エラー" in said) == (True, False)


def test_an_error_of_the_text_is_told_whole():
    # Arrange
    reason = "Undefined control sequence " + "x" * 150 + " end"
    # Act
    said = words.pdf_failed(reason)
    # Assert
    assert reason in said


# EOF
