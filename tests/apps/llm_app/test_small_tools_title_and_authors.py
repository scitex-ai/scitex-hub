"""Title and authors by one sentence.

The first message is word for word a student's of 2026-12-25; the AI answered with
menus that do not exist. The first page of her paper still said "Your Manuscript
Title Here".
"""

import pytest

from apps.infra.llm_app.assistant.small_tools import front_matter
from tests.apps.llm_app.test_small_tools_names_and_language import needs_japanese
from tests.apps.llm_app.test_small_tools_research import (  # noqa: F401 (fixture)
    WRITE,
    free_ai,
)

HERS = "タイトルが英語のままだから「睡眠不足と反応時間」にして。著者は渡辺花子で"


@pytest.mark.parametrize(
    ("message", "title", "authors"),
    [
        (HERS, "睡眠不足と反応時間", [("渡辺花子", "")]),
        (
            "タイトルは睡眠不足と反応時間、著者は渡辺花子（静岡大学）、佐藤一郎（東京大学）",
            "睡眠不足と反応時間",
            [("渡辺花子", "静岡大学"), ("佐藤一郎", "東京大学")],
        ),
        ("著者は渡辺花子と佐藤一郎にして", "", [("渡辺花子", ""), ("佐藤一郎", "")]),
        ("タイトルを「A と B」に変えて", "A と B", []),
        (
            "Set the title to Sleep and time and the authors to Hanako Watanabe",
            "Sleep and time",
            [("Hanako Watanabe", "")],
        ),
        ("タイトルを考えて", "", []),
        ("タイトルを変えたい", "", []),
        ("タイトルは何がいい？", "", []),
        ("著者は誰？", "", []),
        ("著者は私です", "", []),
    ],
)
def test_a_sentence_gives_title_and_authors(message, title, authors):
    # Arrange
    # Act
    front = front_matter.read(message)
    # Assert
    assert (front.title, [(a.name, a.affiliation) for a in front.authors]) == (
        title,
        authors,
    )


def test_an_ai_cannot_put_in_what_the_person_did_not_write():
    # Arrange
    given = {
        "title": "Sleep and time",
        "authors": [{"name": "Hanako Watanabe", "affiliation": "Shizuoka University"}],
    }
    # Act
    front = front_matter.of_ai(given, "my title: Sleep and time, by Hanako Watanabe")
    # Assert
    assert (front.title, front.authors[0].name, front.authors[0].affiliation) == (
        "Sleep and time",
        "Hanako Watanabe",
        "",
    )


SAMPLE = (
    "%% note\n\\author[1]{First Author\\corref{cor1}}\n\\address[1]{Somewhere}\n\n"
    "\\cortext[cor1]{Corresponding author. Email: a@b.c}\n\n%%%% EOF\n"
)


def test_the_authors_file_keeps_its_notes_and_loses_the_sample():
    # Arrange
    people = front_matter.read(
        "著者は渡辺花子（静岡大学）、佐藤一郎（静岡大学）"
    ).authors
    # Act
    text = front_matter.with_authors(SAMPLE, people, "")
    # Assert
    assert text == (
        "%% note\n\\author[1]{渡辺花子}\n\\author[1]{佐藤一郎}\n\n"
        "\\address[1]{静岡大学}\n\n%%%% EOF\n"
    )


def test_an_authors_file_with_own_commands_is_left_alone():
    # Arrange
    text = "\\author{Me}\\orcid{0000}\n"
    # Act
    changed = front_matter.with_authors(text, [front_matter.Author("You There")], "")
    # Assert
    assert changed is None


def _shared(person, name):
    path = person.root / ".scitex/writer/00_shared" / name
    return path.read_text(encoding="utf-8")


@needs_japanese
@pytest.mark.django_db(transaction=True)
def test_one_sentence_sets_them_and_one_takes_them_back(free_ai):  # noqa: F811
    # Arrange
    with free_ai() as (model, person):
        person.ask(WRITE)
        before = _shared(person, "title.tex"), _shared(person, "authors.tex")
        # Act
        answer = person.ask(HERS)
        after = _shared(person, "title.tex"), _shared(person, "authors.tex")
        person.ask("やっぱり戻して")
        back = _shared(person, "title.tex"), _shared(person, "authors.tex")
    # Assert
    assert (
        "睡眠不足と反応時間" in after[0],
        "渡辺花子" in after[1],
        "First Author" in after[1],
        "所属がまだない" in answer,
        back == before,
        len(model.requests),
    ) == (True, True, False, True, True, 0), answer


# EOF
