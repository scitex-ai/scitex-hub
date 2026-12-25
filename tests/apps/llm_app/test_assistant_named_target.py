"""However an argument writes a project's file, the grade check finds it."""

import pytest

from apps.infra.llm_app.assistant.grade_gate import named_target

INSIDE = "/home/ann/proj/demo"


@pytest.fixture
def root(tmp_path):
    folder = tmp_path.resolve() / "demo"
    (folder / "data" / "interviews").mkdir(parents=True)
    (folder / "data" / "interviews" / "a.txt").write_text("words", encoding="utf-8")
    (folder / "data" / "odd [1].txt").write_text("words", encoding="utf-8")
    return folder


@pytest.mark.parametrize(
    "text, named",
    [
        ("data/interviews/a.txt", "data/interviews/a.txt"),
        ("./data/interviews/a.txt", "data/interviews/a.txt"),
        ("/data/interviews/a.txt", "data/interviews/a.txt"),
        ("data/x/../interviews/a.txt", "data/interviews/a.txt"),
        (f"{INSIDE}/data/interviews/a.txt", "data/interviews/a.txt"),
        (f"file://{INSIDE}/data/interviews/a.txt", "data/interviews/a.txt"),
        ("~/proj/demo/data/interviews/a.txt", "data/interviews/a.txt"),
        ("HOST/data/interviews/a.txt", "data/interviews/a.txt"),
        ("data/interviews/*.txt", "data/interviews"),
        ("data/*/a.txt", "data"),
        ("data/odd [1].txt", "data/odd [1].txt"),
    ],
)
def test_each_spelling_names_the_same_file(root, text, named):
    # Arrange
    bases = (str(root), INSIDE, "~/proj/demo")
    # Act
    target = named_target(root, text.replace("HOST", str(root)), bases)
    # Assert
    assert target == root / named


@pytest.mark.parametrize("text", ["../other/a.txt", "a/../../b", "..", ""])
def test_what_leaves_the_project_names_nothing_in_it(root, text):
    # Arrange
    bases = (str(root), INSIDE)
    # Act
    target = named_target(root, text, bases)
    # Assert
    assert target is None


def test_a_longer_project_name_is_not_this_project(root):
    # Arrange
    text = f"{INSIDE}-2/data/interviews/a.txt"
    # Act
    target = named_target(root, text, (INSIDE,))
    # Assert
    assert not target.exists()


@pytest.mark.parametrize("text", ["静岡市の人口は、" * 12, "words " * 400, "data/interviews/" + "あ" * 90])
def test_a_text_too_long_for_a_file_name_names_nothing(root, text):
    # Arrange
    bases = (str(root), INSIDE)
    # Act
    target = named_target(root, text, bases)
    # Assert
    assert target is None


def test_a_pattern_in_a_long_text_still_names_its_folder(root):
    # Arrange
    text = "data/interviews/*" + "あ" * 90
    # Act
    target = named_target(root, text, (str(root),))
    # Assert
    assert target == root / "data/interviews"
