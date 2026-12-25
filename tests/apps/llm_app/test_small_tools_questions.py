"""Sentences with digits, as people write them, and questions after a result.

An engineer asked on 2026-12-25 「B-05（再試験）と B-14（測定できず）は計算に入って
いますか？」 and read "It is not known where 05 comes from".
"""

import pytest
from django.utils import translation

from apps.infra.llm_app.assistant.small_tools import questions, request, result_words
from tests.apps.llm_app.test_small_tools_research import (  # noqa: F401 (fixture)
    Person,
    free_ai,
)

#: Digits that are part of a name, a date, a count ...: nothing to trace.
NO_TRACE = [
    "B-05（再試験）と B-14（測定できず）は計算に入っていますか？",
    "A-03 の値はどこから来た外れ値？",
    "2群を比べて",
    "2 群の比較の根拠を教えて",
    "5 % 水準で有意ですか？",
    "5％水準の根拠は？",
    "95%信頼区間とは何ですか？",
    "30代と40代で違いはありますか？",
    "3行目のデータはどこから入れたの？",
    "表1と図2を論文に入れて",
    "表2の値はどこから来たもの？",
    "図3はどこから作ったの？",
    "2026年12月25日に測定しました",
    "2026-12-25 のデータはどこから取った？",
    "10:30 に会議があります",
    "第3章の書き方を教えて",
    "この20人はどこから来た参加者？",
    "sample_12 is missing, where did it come from?",
    "Is Table 2 in the paper?",
    "Where does Figure 1 come from?",
    "Is it significant at the 5% level?",
    "Compare the 2 groups",
    "What is a 2-way ANOVA?",
    "Python 3.12.1 はどこから入れるの？",
    "先行研究を3つ教えて",
    "どこから始めればいい？",
]
#: Real questions about a number, with the number they mean.
TRACE = [
    ("この589.1ってどこから来た数字？", "589.1"),
    ("582.8はどこから？根拠を見せて", "582.8"),
    ("70.2 の出どころは？", "70.2"),
    ("平均 518.9 はどうやって計算したの？", "518.9"),
    ("この 0.012 の根拠は？", "0.012"),
    ("この20人ってどこから来た数字？", "20"),
    ("表1の 413.47 はどこから来た値？", "413.47"),
    ("B-05 を入れた平均 425.12 の由来は？", "425.12"),
    ("Where does 589.1 come from?", "589.1"),
    ("What is the source of 3.83?", "3.83"),
    ("Where did you get 36.66 from in Table 2?", "36.66"),
]


@pytest.mark.parametrize("text", NO_TRACE)
def test_digits_of_a_name_a_date_or_a_count_are_not_traced(text):
    # Arrange
    # Act
    asked = questions.asks_origin(text)
    # Assert
    assert (asked, request.ORIGIN in request.kinds_of(text)) == (False, False)


@pytest.mark.parametrize(("text", "number"), TRACE)
def test_a_real_question_about_a_number_is_traced(text, number):
    # Arrange
    # Act
    kinds = request.kinds_of(text)
    # Assert
    assert (kinds, questions.traceable(text)[0]) == ([request.ORIGIN], number)


@pytest.mark.parametrize(
    ("text", "topics"),
    [
        ("どの行が計算に入っていますか？", ["rows"]),
        ("除外した行はありますか", ["rows"]),
        ("何人のデータ？", ["rows"]),
        ("どの検定を使ったの？", ["test"]),
        ("なぜこの検定なの？", ["why"]),
        ("平均はいくつ？", ["means"]),
        ("標準偏差を教えて", ["means"]),
        ("差は有意ですか？", ["found"]),
        ("合金 B は本当に強いですか？", ["found"]),
        ("どちらのほうが高い？", ["found"]),
        ("Which test did you use?", ["test"]),
        ("Why this test?", ["why"]),
        ("Is the difference significant at the 5% level?", ["found"]),
        ("Were any rows excluded?", ["rows"]),
        # work to be done, a lesson, or something else
        ("もう一度比べて", []),
        ("B-05 を外して計算し直して", []),
        ("p値とは何ですか？", []),
        ("Welch の検定の仮定を説明して", []),
        ("What is a p-value?", []),
        ("考察には何を書くといい？", []),
        ("ありがとう", []),
        ("次は何をすればいい？", []),
    ],
)
def test_a_question_after_a_result_is_told_from_an_order(text, topics):
    # Arrange
    # Act
    found = questions.topics_of(text)
    # Assert
    assert found == topics


@pytest.mark.parametrize(
    ("text", "kinds"),
    [
        ("2つの合金を比べて、図は PNG か PDF で保存してください", ["compare"]),
        ("グループを比べて。グラフはPDF形式で", ["compare"]),
        ("比べて、論文に書いて、PDFで見せて", ["compare", "write", "pdf"]),
        ("論文のPDFを見せて", ["pdf"]),
        ("PDFで見せて", ["pdf"]),
    ],
)
def test_a_figure_as_a_pdf_file_is_not_the_paper(text, kinds):
    # Arrange
    # Act
    found = request.kinds_of(text)
    # Assert
    assert found == kinds


TABLE = "﻿試験片,合金,引張強さ (MPa),備考\nA-01,A,425.0,\nB-05,B,408.2,再試験\nB-14,B,,測定できず\n"
RESULT = {
    "table": "t.csv",
    "value": "引張強さ (MPa)",
    "groups": [
        {"name": "A", "n": 14, "mean": 413.471, "sd": 8.364, "median": 411.15},
        {"name": "B", "n": 13, "mean": 425.115, "sd": 12.923, "median": 425.8},
    ],
    "test": {
        "id": "ttest_welch",
        "name": "Welch's t-test",
        "symbol": "t",
        "statistic": 2.76,
        "df": 20.31,
        "p_text": "= .012",
        "significant": True,
        "effect_size": 1.08,
        "effect_name": "Cohen's d",
    },
    "difference": 11.644,
    "rows": {
        "read": 28,
        "used": 27,
        "left_out": [
            {"name": "B-14", "line": 4, "why": "no_value", "remark": "測定できず"}
        ],
        "marked": [{"name": "B-05", "line": 3, "remark": "再試験"}],
    },
}


def _answer(text, tmp_path):
    table = tmp_path / "t.csv"
    table.write_text(TABLE, encoding="utf-8")
    named = questions.rows_named(text, table)
    with translation.override("ja"):
        said = result_words.answer(RESULT, questions.topics_of(text, named), named, str)
    return said.replace("\\", "")


def test_the_engineers_question_is_answered(tmp_path):
    # Arrange
    text = "質問に答えてください。計算はやり直さなくていいです。" + NO_TRACE[0]
    # Act
    said = _answer(text, tmp_path)
    # Assert
    assert (
        "B-05（再試験）: 使いました" in said,
        "B-14（値なし・測定できず）: 使っていません" in said,
        "分かりません" in said,
    ) == (True, True, False), said


def test_the_engineers_second_question_is_one_about_the_result():
    """Read on dev as the order to call group B "14" (2026-12-25)."""
    # Arrange
    text = (
        "B は 14 行あるのに n = 13 です。空の行と、備考に「再試験」とある行はどう扱いましたか？ "
        "再試験の行を除いたら結果は変わりますか？ なぜウェルチの t 検定を選んだのですか？"
    )
    # Act
    topics = questions.topics_of(text)
    # Assert
    assert topics == [questions.ROWS, questions.WHY]


def test_a_row_without_a_remark_is_answered_too(tmp_path):
    # Arrange
    # Act
    said = _answer("A-01 は計算に入っていますか？", tmp_path)
    # Assert
    assert "A-01: 使いました" in said, said


def test_rows_left_out_and_rows_with_a_remark_are_always_said():
    # Arrange
    # Act
    with translation.override("ja"):
        said = result_words.rows_used(RESULT).replace("\\", "")
    # Assert
    assert said == (
        "使わなかった行：B-14（値なし・測定できず）。28 行のうち 27 行を使いました。"
        "備考のある行：B-05（再試験）。これは使いました。外すときは教えてください。"
    )


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("visibility", ["public", "private"])
@pytest.mark.parametrize(
    "text", ["PDFにして", "2群を比べて図にして", "結果を論文に書いて"]
)
def test_work_asked_on_a_page_of_somebody_elses_project_is_answered(
    free_ai,  # noqa: F811
    tmp_path,
    visibility,
    text,
):
    """「PDFにして」 on a page of a project one may not work in got no answer (2026-12-25)."""
    # Arrange
    with free_ai() as (_model, person):
        other = Person(tmp_path)
        type(other.project).objects.filter(pk=other.project.pk).update(
            visibility=visibility
        )
        person.project_ref = f"{other.user.username}/{other.project.slug}"
        before = sorted(str(path) for path in other.root.rglob("*"))
        # Act
        said = person.ask(text)
    # Assert — the person is told why, and nothing of the other project changed.
    assert (
        "作業する権限がない" in said,
        sorted(str(path) for path in other.root.rglob("*")) == before,
    ) == (True, True), said


# EOF
