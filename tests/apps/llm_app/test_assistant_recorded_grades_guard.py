"""The chat's AI may not take away a grade that a ``source.json`` records."""

import json
from types import SimpleNamespace

import pytest

from apps.infra.llm_app.assistant import grade_gate


@pytest.fixture
def root(tmp_path):
    """A confidential interview, a public folder inside a record, a plain one."""
    interview = tmp_path / "data" / "interviews" / "mayor"
    (interview / "pages").mkdir(parents=True)
    (interview / "pages" / "1.txt").write_text("words", encoding="utf-8")
    (interview / "source.json").write_text(
        json.dumps({"confidentiality": "confidential"}), encoding="utf-8"
    )
    page = tmp_path / "data" / "web-sources" / "page"
    page.mkdir(parents=True)
    (page / "source.json").write_text(json.dumps({"title": "T"}), encoding="utf-8")
    (page / "page.txt").write_text("words", encoding="utf-8")
    return tmp_path


RECORD = "data/interviews/mayor/source.json"


@pytest.mark.parametrize(
    "source, destination, lowered",
    [
        # out of the folder that holds the record
        ("data/interviews/mayor/pages/1.txt", "data/1.txt", True),
        ("data/interviews/mayor/pages", "data/pages", True),
        # the record moves along
        ("data/interviews/mayor", "archive/mayor", False),
        ("data/interviews", "archive", False),
        # stays under it, or never had one
        ("data/interviews/mayor/pages/1.txt", "data/interviews/mayor/1.txt", False),
        ("data/web-sources/page/page.txt", "notes/page.txt", False),
        ("data/web-sources/page/page.txt", "data/interviews/mayor/p.txt", False),
    ],
)
def test_a_move_may_not_leave_the_recorded_grade_behind(
    root, source, destination, lowered
):
    # Arrange
    paths = (source, destination)
    # Act
    found = grade_gate._lowered(root, *paths)
    # Assert
    assert (found is not None) is lowered


@pytest.mark.parametrize(
    "verb, path, content, refused",
    [
        ("delete", RECORD, None, True),
        ("move", RECORD, None, True),
        ("update", RECORD, None, True),
        ("update", RECORD, "{}", True),
        ("update", RECORD, '{"confidentiality": "public"}', True),
        ("create", RECORD, '{"confidentiality": "internal"}', True),
        ("update", RECORD, '{"confidentiality": "confidential", "n": 1}', False),
        ("delete", "data/web-sources/page/source.json", None, False),
        ("delete", "data/interviews/mayor/pages/1.txt", None, False),
    ],
)
def test_a_recorded_grade_is_neither_removed_nor_lowered(
    root, verb, path, content, refused
):
    # Arrange
    op = SimpleNamespace(verb=verb, package="hub")
    # Act
    found = grade_gate._record_lowers(root, op, path, content)
    # Assert
    assert found is refused
