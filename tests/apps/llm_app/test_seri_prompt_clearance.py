"""SERI's page text holds only what the AI it goes to may receive."""

import json

import pytest

from apps.infra.llm_app.assistant import app_prompt
from apps.infra.llm_app.views import seri_prompt

SAID = "市長の発言です"
NUMBERS = "city,people"


@pytest.fixture
def root(tmp_path):
    """One interview and one data set; both ungraded, so internal."""
    talk = tmp_path / "data" / "interviews" / "mayor"
    talk.mkdir(parents=True)
    (talk / "README.md").write_text("# 市長会見", encoding="utf-8")
    (talk / "transcript.json").write_text(
        json.dumps({"segments": [{"text": SAID}]}), encoding="utf-8"
    )
    data = tmp_path / "data" / "public-data" / "census"
    data.mkdir(parents=True)
    (data / "t.csv").write_text(NUMBERS, encoding="utf-8")
    return tmp_path


def _grade(root, path, grade):
    (root / ".scitex").mkdir(exist_ok=True)
    (root / ".scitex" / "grades.yaml").write_text(
        f"grades:\n  - path: {path}\n    grade: {grade}\n", encoding="utf-8"
    )


@pytest.mark.parametrize("clearance, given", [("internal", True), ("public", False)])
@pytest.mark.parametrize("content", [SAID, "市長会見", NUMBERS])
def test_an_outside_ai_gets_no_ungraded_material(root, content, clearance, given):
    # Arrange
    project = root
    # Act
    text = seri_prompt.seri_prompt(project, clearance)
    # Assert
    assert (content in text) is given


def test_a_confidential_interview_is_left_out_for_an_internal_ai(root):
    # Arrange
    _grade(root, "data/interviews/", "confidential")
    # Act
    text = seri_prompt.seri_prompt(root, "internal")
    # Assert
    assert SAID not in text


def test_data_the_user_graded_public_goes_to_an_outside_ai(root):
    # Arrange
    _grade(root, "data/public-data/", "public")
    # Act
    text = seri_prompt.seri_prompt(root, "public")
    # Assert
    assert NUMBERS in text


def test_an_interview_the_user_graded_public_goes_to_an_outside_ai(root):
    # Arrange
    _grade(root, "data/interviews/mayor/", "public")
    # Act
    text = seri_prompt.seri_prompt(root, "public")
    # Assert
    assert SAID in text


def test_the_text_says_that_something_was_left_out(root):
    # Arrange
    project = root
    # Act
    text = seri_prompt._interviews(project, "public")
    # Assert
    assert seri_prompt.WITHHELD in text


def test_the_provider_is_told_the_clearance(root):
    # Arrange
    request = app_prompt.AppPromptRequest(
        user=None,
        path="/apps/seri/",
        project_root=root,
        language="ja",
        can_act=True,
        clearance="public",
    )
    # Act
    text = seri_prompt.assistant_prompt(request)
    # Assert
    assert SAID not in text


@pytest.mark.parametrize(
    "rules, clearance, given",
    [
        ({}, "internal", True),
        ({}, "public", False),
        ({"data/surveys/": "confidential"}, "internal", False),
        ({".scitex/seri/runs/": "confidential"}, "internal", False),
        ({"data/surveys/": "public"}, "public", False),
        ({"data/surveys/": "public", ".scitex/seri/runs/": "public"}, "public", True),
    ],
)
def test_survey_counts_need_the_sheets_and_the_run(tmp_path, rules, clearance, given):
    # Arrange
    (tmp_path / ".scitex" / "seri" / "runs" / "r1").mkdir(parents=True)
    (tmp_path / "data" / "surveys").mkdir(parents=True)
    lines = [f"  - path: {path}\n    grade: {grade}\n" for path, grade in rules.items()]
    if lines:  # an empty list counts as a broken file
        (tmp_path / ".scitex" / "grades.yaml").write_text(
            "grades:\n" + "".join(lines), encoding="utf-8"
        )
    # Act
    allowed = seri_prompt._may_get_survey(tmp_path, "r1", clearance)
    # Assert
    assert allowed is given
