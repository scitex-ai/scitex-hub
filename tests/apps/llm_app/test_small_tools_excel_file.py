"""An Excel file goes the whole way in the chat, without a program.

The first page says so ("Hand over an Excel or CSV table and ask in the chat"):
comparison, figure and the paragraph in the paper, with the numbers of the same
table as in test_small_tools_research.py.
"""

import csv
import io

import openpyxl
import pytest

from tests.apps.llm_app.test_small_tools_research import (  # noqa: F401
    COMPARE,
    WRITE,
    _numbers_of_truth,
    _paragraph,
    free_messages,
    table_text,
)

pytestmark = pytest.mark.django_db(transaction=True)


def _as_excel(person) -> None:
    """The person's table as Excel saves it, in place of the CSV file."""
    (person.root / "hannou_jikan.csv").unlink()
    book = openpyxl.Workbook()
    for row in csv.reader(io.StringIO(table_text())):
        book.active.append([int(cell) if cell.isdigit() else cell for cell in row])
    book.save(person.root / "hannou_jikan.xlsx")


def test_an_excel_table_is_compared_with_a_figure(free_messages):  # noqa: F811
    # Arrange
    with free_messages() as (_model, person):
        _as_excel(person)
        # Act
        answer = person.ask(COMPARE)
        figure = (person.root / "figures/hannou_jikan.png").is_file()
    # Assert
    assert (_numbers_of_truth(answer), figure) == ([], True), answer


def test_an_excel_table_ends_as_a_paragraph_of_the_paper(free_messages):  # noqa: F811
    # Arrange
    with free_messages() as (_model, person):
        _as_excel(person)
        person.ask(COMPARE)
        # Act
        person.ask(WRITE)
        paragraph = _paragraph(person)
    # Assert
    assert r"\vclaim{" in paragraph
