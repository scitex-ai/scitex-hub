"""A project's material grades (``.scitex/grades.yaml``) decide which AI may receive a file.

Real project folders under ``tmp_path`` with real grades files; no stand-ins.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.infra.project_app.services import grades


def _project(tmp_path: Path, rules: str | None) -> Path:
    root = tmp_path / "lab"
    (root / "sources" / "interviews").mkdir(parents=True)
    (root / "sources" / "interviews" / "a.txt").write_text("said")
    (root / "sources" / "press.pdf").write_text("pdf")
    (root / "notes.md").write_text("n")
    if rules is not None:
        (root / ".scitex").mkdir()
        (root / ".scitex" / "grades.yaml").write_text(rules)
    return root


RULES = """\
grades:
  - path: sources/
    grade: confidential
  - path: "*.pdf"
    grade: internal
  - path: sources/press.pdf
    grade: public
"""


def test_an_ungraded_project_file_is_internal(tmp_path):
    # Arrange
    root = _project(tmp_path, None)

    # Act
    grade = grades.grade_of(root, "notes.md")

    # Assert
    assert grade == "internal"


def test_a_folder_rule_grades_everything_inside_it(tmp_path):
    # Arrange
    root = _project(tmp_path, RULES)

    # Act
    grade = grades.grade_of(root, "sources/interviews/a.txt")

    # Assert
    assert grade == "confidential"


def test_the_last_matching_rule_decides(tmp_path):
    # Arrange: sources/ is confidential, *.pdf internal, then press.pdf public.
    root = _project(tmp_path, RULES)

    # Act
    grade = grades.grade_of(root, "sources/press.pdf")

    # Assert
    assert grade == "public"


def test_a_folder_carries_the_highest_grade_inside_it(tmp_path):
    # Arrange: only one file inside the root is confidential.
    root = _project(
        tmp_path,
        "grades:\n  - path: sources/interviews/a.txt\n    grade: confidential\n",
    )

    # Act
    grade = grades.grade_of(root, "", folder=True)

    # Assert
    assert grade == "confidential"


@pytest.mark.parametrize(
    "broken",
    [
        "grades: [",  # not YAML
        "grades:\n  - path: notes.md\n    grade: secret\n",  # unknown grade
        "grades:\n  - path: ../elsewhere\n    grade: public\n",  # outside the project
        "- just a list\n",  # no grades: key
    ],
)
def test_a_broken_grades_file_makes_every_file_confidential(tmp_path, broken):
    # Arrange
    root = _project(tmp_path, broken)

    # Act
    grade = grades.grade_of(root, "notes.md")

    # Assert
    assert grade == "confidential"


def test_a_fixed_grades_file_is_read_again(tmp_path):
    # Arrange: first broken (fails closed), then fixed with another size.
    root = _project(tmp_path, "grades: [")
    grades.grade_of(root, "notes.md")
    (root / ".scitex" / "grades.yaml").write_text(
        "grades:\n  - path: notes.md\n    grade: public\n"
    )

    # Act
    grade = grades.grade_of(root, "notes.md")

    # Assert
    assert grade == "public"


def test_an_ai_cleared_for_internal_is_refused_a_confidential_file(tmp_path):
    # Arrange
    root = _project(tmp_path, RULES)

    # Act
    refused = grades.check(root, "sources/interviews/a.txt", "internal", "Groq")

    # Assert
    assert (refused.grade, refused.clearance, refused.destination) == (
        "confidential",
        "internal",
        "Groq",
    )


def test_an_ai_cleared_for_confidential_may_receive_it(tmp_path):
    # Arrange
    root = _project(tmp_path, RULES)

    # Act
    refused = grades.check(root, "sources/interviews/a.txt", "confidential")

    # Assert
    assert refused is None


def test_a_public_only_ai_is_refused_an_ungraded_file(tmp_path):
    # Arrange
    root = _project(tmp_path, None)

    # Act
    refused = grades.check(root, "notes.md", "public")

    # Assert
    assert refused is not None


def test_the_refusal_says_why_in_japanese(tmp_path):
    # Arrange
    root = _project(tmp_path, RULES)
    refused = grades.check(root, "sources/interviews/a.txt", "internal", "Groq")

    # Act
    text = refused.message("ja")

    # Assert
    assert text == (
        "「sources/interviews/a.txt」の等級は confidential です。選ばれた AI"
        "（Groq）が受け取れるのは internal までなので、この資料は送っていません。"
    )


def test_setting_a_grade_replaces_the_rule_for_that_path(tmp_path):
    # Arrange: sources/ is confidential; regrade the folder as internal.
    root = _project(tmp_path, RULES)

    # Act
    grades.set_grade(root, "sources", "internal")

    # Assert
    assert [(r.path, r.grade) for r in grades.rules_of(root)] == [
        ("*.pdf", "internal"),
        ("sources/press.pdf", "public"),
        ("sources/", "internal"),
    ]


def test_setting_a_grade_creates_the_grades_file(tmp_path):
    # Arrange
    root = _project(tmp_path, None)

    # Act
    grade = grades.set_grade(root, "notes.md", "confidential")

    # Assert
    assert (grade, grades.grade_of(root, "notes.md")) == ("confidential", "confidential")


def test_a_broken_grades_file_is_never_overwritten(tmp_path):
    # Arrange
    root = _project(tmp_path, "grades: [")

    # Act
    with pytest.raises(grades.GradesFileError):
        grades.set_grade(root, "notes.md", "public")

    # Assert
    assert (root / ".scitex" / "grades.yaml").read_text() == "grades: ["
