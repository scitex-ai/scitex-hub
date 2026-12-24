"""The person's own names and the language of the paper, read without an AI.

The first two sentences are word for word those of a student on 2026-12-25. The
AI answered her that she should upload the table again.
"""

import json

import pytest

from apps.infra.llm_app.assistant.small_tools import (
    paper,
    results_paragraph,
    shown_names,
)
from apps.infra.llm_app.assistant.small_tools.english import meaning, translated
from tests.apps.llm_app.test_small_tools_parts import CLAIMS, RESULT, WORDS

KNOWN = ["participant", "group", "rt_ms", "control", "sleep_loss", "統制", "反応時間"]
FIRST = (
    "え、英語なの？日本語がいいんだけど。あとRt_msって変だから反応時間（ミリ秒）にして"
)
SECOND = "さっき渡したよ。同じ表だよ。論文の段落を日本語に直して"


@pytest.mark.parametrize(
    ("message", "names"),
    [
        (FIRST, {"rt_ms": "反応時間（ミリ秒）"}),
        (SECOND, {}),
        ("control は通常睡眠", {"control": "通常睡眠"}),
        (
            "controlは通常睡眠、sleep_lossは睡眠不足にして、論文に書いて",
            {"control": "通常睡眠", "sleep_loss": "睡眠不足"},
        ),
        ("「rt_ms」を「反応時間」に変えて", {"rt_ms": "反応時間"}),
        ("統制は control にして", {"統制": "control"}),
        ("Write rt_ms as reaction time (ms).", {"rt_ms": "reaction time (ms)"}),
        ("control は何人？", {}),
        ("rt_msを比べて", {}),
        ("rt_msは有意ですか", {}),
        ("rt_msを縦軸にして", {}),
        ("controlを減らしてグラフにして", {}),
        ("controlは不要", {}),
        ("この表をgroupで比べて、図もお願い", {}),
    ],
)
def test_a_sentence_gives_the_names_it_means(message, names):
    # Arrange
    # Act
    wish = shown_names.read(message, KNOWN)
    # Assert
    assert wish.names == names


#: An engineer's table on 2026-12-25: the column 合金 with the groups A and B.
ALLOYS = ["試験片", "合金", "引張強さ (MPa)", "備考", "A", "B"]


@pytest.mark.parametrize(
    ("message", "names"),
    [
        (
            "結果を日本語で論文に書いて。Aは「合金A」、Bは「合金B」と書いて",
            {"A": "合金A", "B": "合金B"},
        ),
        ("Bは合金B、Aは合金A", {"A": "合金A", "B": "合金B"}),
        ("合金は材料と書いて", {"合金": "材料"}),
        ("合金Aは強いですか？", {}),
        ("B は 14 行あるのに n = 13 です。空の行はどう扱いましたか？", {}),
        ("B は 13 です", {}),
    ],
)
def test_counts_and_parts_of_words_are_no_names(message, names):
    # Arrange
    # Act
    wish = shown_names.read(message, ALLOYS)
    # Assert
    assert (wish.names, wish.refused) == (names, [])


def test_a_new_name_that_brings_a_number_is_not_taken():
    # Arrange
    message = "controlは8時間睡眠にして"
    # Act
    wish = shown_names.read(message, KNOWN)
    # Assert
    assert (wish.names, wish.refused) == ({}, ["8時間睡眠"])


@pytest.mark.parametrize(
    ("message", "language"),
    [
        (FIRST, "ja"),
        (SECOND, "ja"),
        ("段落を英語にして", "en"),
        ("英語じゃなくて日本語で", "ja"),
        ("in English please", "en"),
        ("日本語で答えて", ""),
        ("結果を論文に書いて", ""),
    ],
)
def test_a_sentence_gives_the_language_of_the_paper(message, language):
    # Arrange
    # Act
    found = shown_names.language_in(message)
    # Assert
    assert found == language


def _paper(root, **chapters):
    folder = (root / ".scitex/writer" / paper.SECTION).parent
    folder.mkdir(parents=True)
    for name, text in chapters.items():
        (folder / f"{name}.tex").write_text(text, encoding="utf-8")


#: The Hub requires a Writer that sets Japanese; an older one here says so.
needs_japanese = pytest.mark.skipif(
    not paper.can_be_japanese(), reason="the installed scitex-writer sets no Japanese"
)


def test_no_japanese_paragraph_where_its_letters_would_be_lost(tmp_path, environ):
    # Arrange: an engine without the Japanese part.
    (tmp_path / "engine").mkdir()
    environ.set("SCITEX_WRITER_ENGINE_ROOT", str(tmp_path / "engine"))
    # Act
    found = shown_names.language_of(tmp_path, "結果を日本語で論文に書いて")
    # Assert
    assert found == "en"


STUB = "\\section{Methods}\nReplace this with your methods. Describe study design.\n"
OWN = "\\section{Methods}\nWe asked forty students to press a button as fast as they could.\n"


@pytest.mark.parametrize(
    ("message", "methods", "language"),
    [
        ("結果を論文に書いて", STUB, "ja"),
        ("結果を論文に書いて", OWN, "en"),
        ("結果を日本語で論文に書いて", OWN, "ja"),
        ("Write the results into the paper", STUB, "en"),
    ],
)
@needs_japanese
def test_the_paragraph_follows_the_person_and_his_paper(
    tmp_path, message, methods, language
):
    # Arrange
    ours = results_paragraph.block("t", "The mean of one group was higher than all.")
    _paper(tmp_path, methods=methods, results=ours)
    # Act
    found = shown_names.language_of(tmp_path, message)
    # Assert
    assert found == language


def test_names_are_kept_for_the_project_beside_the_data(tmp_path):
    # Arrange
    (tmp_path / "times.csv").write_text("group,rt_ms\na,1\nb,2\n")
    before = (tmp_path / "times.csv").read_bytes()
    wish = shown_names.read(
        "rt_msは反応時間（ミリ秒）にして", shown_names.known(tmp_path)
    )
    # Act
    shown_names.store(tmp_path, wish)
    kept = shown_names.load(tmp_path)
    # Assert
    assert (
        shown_names.shown(kept, "rt_ms", "ja"),
        shown_names.shown(kept, "rt_ms", "en"),
        (tmp_path / "times.csv").read_bytes() == before,
    ) == ("反応時間（ミリ秒）", "reaction time (ms)", True)


def test_a_broken_file_of_names_counts_as_none(tmp_path):
    # Arrange
    (tmp_path / "config").mkdir()
    (tmp_path / shown_names.FILE).write_text(json.dumps({"names": ["x"]}))
    # Act
    kept = shown_names.load(tmp_path)
    # Assert
    assert kept == {"language": "", "names": {}}


@pytest.mark.parametrize(
    ("name", "english"),
    [
        ("反応時間（ミリ秒）", "reaction time (ms)"),
        ("得点", "score"),
        ("謎の値（個）", ""),
    ],
)
def test_an_english_word_comes_from_the_japanese_name(name, english):
    # Arrange
    # Act
    found = translated(name)
    # Assert
    assert found == english


@pytest.mark.parametrize(
    ("column", "said"), [("RT_ms", "reaction time"), ("rt", ""), ("xyz", "")]
)
def test_only_a_clear_code_is_put_into_words(column, said):
    # Arrange
    # Act
    found = meaning(column, "en")
    # Assert
    assert found == said


def _read(result, words, language="en"):
    text, used = results_paragraph.paragraph(
        "times", result, CLAIMS, words, "", language
    )
    return results_paragraph.as_read(text, CLAIMS), text, used


def test_the_japanese_paragraph():
    # Arrange
    result = {**RESULT, "difference": 70.2}
    result["test"] = {**RESULT["test"], "id": "ttest_welch"}
    names = {n: n for n in ("反応時間", "統制", "睡眠不足")}
    # Act
    read, _text, _used = _read(result, names, "ja")
    # Assert
    assert read == (
        "反応時間を、統制（$n$ = 20, $M$ = 518.9, $SD$ = 52.1）と睡眠不足（$n$ = 20, "
        "$M$ = 589.1, $SD$ = 63.3）の間でWelchの$t$検定により比較した。睡眠不足の平均は"
        "統制より70.2高く、この差は統計的に有意であった（$t$(36.66) = 3.83, $p$ < .001, "
        "$d$ = 1.21）。"
    )


def test_both_languages_use_the_same_claims():
    # Arrange
    result = {**RESULT, "difference": 70.2}
    names = {n: n for n in ("反応時間", "統制", "睡眠不足")}
    # Act
    japanese, english = _read(result, names, "ja")[2], _read(result, WORDS)[2]
    # Assert
    assert sorted(japanese) == sorted(english)


def test_no_sentence_starts_with_a_columns_code():
    # Arrange
    result = {**RESULT, "value": "rt_ms", "difference": 70.2}
    words = {**WORDS, "rt_ms": "rt_ms"}
    # Act
    read, _text, _used = _read(result, words)
    # Assert
    assert read.startswith("The values of rt\\_ms were compared between the groups")


def test_a_known_code_is_said_in_words_with_the_code_beside_it():
    # Arrange
    result = {**RESULT, "value": "rt_ms", "difference": 70.2}
    words = {**WORDS, "rt_ms": "reaction time (rt_ms)"}
    # Act
    read, _text, _used = _read(result, words)
    # Assert
    assert read.startswith("Reaction time (rt\\_ms) was compared between the groups")


@pytest.mark.parametrize("language", ["en", "ja"])
def test_every_number_is_printed_from_its_claim(language):
    # Arrange: digits outside \\vclaim would be numbers nobody can trace.
    result = {**RESULT, "difference": 70.2}
    # Act
    _said, text, used = _read(result, WORDS, language)
    left = results_paragraph._VCLAIM.sub("", text)
    # Assert
    assert ([c for c in left if c.isdigit()], len(used)) == ([], 11)


@pytest.mark.parametrize(
    ("value", "printed"),
    [
        ({"value": 0.0004, "template": "< .001"}, "$< .001$"),
        ({"value": -3.83}, "$-3.83$"),
        ({"value": 3.83}, None),
    ],
)
def test_signs_are_printed_as_signs(value, printed):
    # Arrange
    # Act
    made = results_paragraph.typeset(value)
    # Assert
    assert made.get("template_nature") == printed


def test_a_lower_mean_is_said_in_words_and_not_with_a_minus():
    # Arrange
    result = {**RESULT, "difference": -70.2}
    # Act
    read, _text, _used = _read(result, WORDS)
    # Assert
    assert "The mean of sleep-deprived was 70.2 lower than that of control" in read


def test_a_record_that_registered_a_minus_is_to_be_made_again():
    # Arrange
    claims = {**CLAIMS, "times_difference": {"value": {"value": -70.2}}}
    # Act
    # Assert
    with pytest.raises(results_paragraph.NotRegistered):
        results_paragraph.paragraph(
            "times", {**RESULT, "difference": -70.2}, claims, WORDS
        )


# EOF
