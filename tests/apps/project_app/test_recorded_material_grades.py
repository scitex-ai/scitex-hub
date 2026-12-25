"""A grade recorded beside a material (``source.json``) counts when it is stricter."""

import json

import pytest

from apps.infra.project_app.services import grades


def _project(root, *, rules="", record=None, text=None):
    """A project with one source folder, its record and its grades file."""
    folder = root / "data" / "sources" / "interview"
    (folder / "pages").mkdir(parents=True)
    (folder / "page.txt").write_text("words", encoding="utf-8")
    (folder / "pages" / "1.txt").write_text("words", encoding="utf-8")
    (root / "data" / "other.txt").write_text("words", encoding="utf-8")
    if record is not None or text is not None:
        body = text if text is not None else json.dumps(record)
        (folder / "source.json").write_text(body, encoding="utf-8")
    if rules:
        (root / ".scitex").mkdir()
        (root / grades.GRADES_FILE).write_text(rules, encoding="utf-8")
    return root


CONFIDENTIAL = {"confidentiality": "confidential"}


@pytest.mark.parametrize(
    "path, refused",
    [
        ("data/sources/interview/page.txt", True),
        ("data/sources/interview/pages/1.txt", True),
        ("data/sources/interview", True),
        ("data", True),
        ("data/other.txt", False),
    ],
)
def test_a_confidential_record_keeps_its_folder_in(tmp_path, path, refused):
    # Arrange
    root = _project(tmp_path, record=CONFIDENTIAL)
    # Act
    answer = grades.check(root, path, "internal")
    # Assert
    assert (answer is not None) is refused


def test_an_ai_cleared_for_confidential_receives_it(tmp_path):
    # Arrange
    root = _project(tmp_path, record=CONFIDENTIAL)
    # Act
    answer = grades.check(root, "data/sources/interview/page.txt", "confidential")
    # Assert
    assert answer is None


def test_a_public_record_does_not_loosen_the_default(tmp_path):
    # Arrange
    root = _project(tmp_path, record={"confidentiality": "public"})
    # Act
    answer = grades.check(root, "data/sources/interview/page.txt", "public")
    # Assert
    assert answer.grade == "internal"


def test_a_public_rule_does_not_loosen_the_record(tmp_path):
    # Arrange
    rules = "grades:\n  - path: data/\n    grade: public\n"
    root = _project(tmp_path, record=CONFIDENTIAL, rules=rules)
    # Act
    answer = grades.check(root, "data/sources/interview/page.txt", "internal")
    # Assert
    assert answer.grade == "confidential"


@pytest.mark.parametrize(
    "text", ["{not json", "[]", '{"confidentiality": "secret"}', '{"confidentiality": 3}']
)
def test_a_record_that_cannot_be_understood_keeps_it_in(tmp_path, text):
    # Arrange
    root = _project(tmp_path, text=text)
    # Act
    grade = grades.recorded_grade(root, "data/sources/interview/page.txt")
    # Assert
    assert grade == "confidential"


@pytest.mark.parametrize("record", [None, {}, {"confidentiality": ""}, {"title": "T"}])
def test_without_a_stated_grade_nothing_is_recorded(tmp_path, record):
    # Arrange
    root = _project(tmp_path, record=record)
    # Act
    grade = grades.recorded_grade(root, "data/sources/interview/page.txt")
    # Assert
    assert grade is None
