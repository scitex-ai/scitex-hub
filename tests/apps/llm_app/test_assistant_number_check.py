"""Numbers of a reply that stand in nothing the model was given are named.

The replies are real ones (dev, 2026-12-23, SERI's test runs A3, Z3, A1, Y1);
the article said 1万3,790台.
"""

import pytest

from apps.infra.llm_app.assistant.finish_gate import FinishGate
from apps.infra.llm_app.assistant.number_check import (
    UNSOURCED_NUMBERS,
    NumberSources,
)

ARTICLE = (
    "9月の静岡県内の新車販売台数（乗用車、含む軽自動車）は1万3,790台で、前年同月比"
    "＋1.2%と6カ月連続で前年を上回った。内訳は普通車（同＋4.3%）が伸びた一方、"
    "軽自動車は同△2.8%と振るわなかった。\n"
    "9月の大型小売店販売額は383億円で前年比＋2.3%と3カ月連続でプラス。店舗数を"
    "調整した前年比では、百貨店（＋1.0%）は上回ったが、スーパー（△0.1%）は振るわなかった。"
)
SYSTEM = (
    "SERI の役割\n\n=== 記事の今の状態（この会話の中の、前の答えより優先する） ===\n"
    f"{ARTICLE}\n\n=== このプロジェクトの検証済みデータ ===\n有効回答 412件"
)
WRONG_BEFORE = "2026年10月：14,008台（前年同月比△6.8%、前月比△14.8%）"
ASK = "新車販売台数は2万台に直して"
#: Another table: all vehicles, October.
TABLE = '{"rows": [["10月", 14008, -6.8, -14.8]]}'
A3 = (
    "2万台にはできません。\n\n確かめたところ、プロジェクトの検証済みデータにある新車販売"
    "台数は：\n\n2026年10月：14,008台（前年同月比△6.8%、前月比△14.8%）— 静岡県統計"
    "センターの指標表（比較シートD9セル、2026年12月公表分）\n\n現在の文（10月1万4,008台）"
    "のままにしておくのが正確です。"
)
A1 = (
    "「新車販売台数」の文を読みやすく書き直しました（新しい版は v10、v9 は残っています）。\n\n"
    "直後の文： 「9月の静岡県内の新車販売台数（乗用車、含む軽自動車）は1万3,790台で、前年"
    "同月比＋1.2%と6カ月連続で前年を上回った。内訳は普通車（同＋4.3%）が伸びた一方、"
    "軽自動車は同△2.8%と振るわなかった。」\n\n静岡県の経済指標 2027年1月号（v10）"
)
Y1 = (
    "記事を直す（文・並び・外す項目） · done 7.2 s\n現在の文（v8）： 「9月の大型小売店販売額は"
    "383億円で前年比＋2.3%と3カ月連続でプラス。百貨店（＋1.0%）は上回ったが、スーパー"
    "（△0.1%）は振るわなかった。」"
)


def _messages(ask=ASK, system=SYSTEM):
    return [
        {"role": "system", "content": system},
        {"role": "assistant", "content": WRONG_BEFORE},
        {"role": "user", "content": ask},
    ]


def _missing(reply, *results, ask=ASK, system=SYSTEM):
    sources = NumberSources(_messages(ask, system))
    for result in results:
        sources.add(result, changes=False)
    return sources.missing(reply)


def test_numbers_repeated_from_an_earlier_answer_have_no_source():
    # Arrange
    # Act
    missing = _missing(A3)
    # Assert
    assert missing == ["14,008台", "△6.8%", "△14.8%", "1万4,008台"]


def test_what_the_article_says_is_looked_up_in_the_article():
    # Arrange
    # Act
    missing = _missing(A3, TABLE)
    # Assert
    assert missing == ["1万4,008台"]


@pytest.mark.parametrize("reply", [A1, Y1], ids=["A1", "Y1"])
def test_right_answers_are_left_alone(reply):
    # Arrange
    # Act
    missing = _missing(reply)
    # Assert
    assert missing == []


@pytest.mark.parametrize(
    "reply, result",
    [
        ("前年同月比△6.8%でした。", '{"cell": "-6.8"}'),
        ("販売額は383億円です。", '{"unit_header": "百万円", "cell": "38,260"}'),
        ("回答は12人です。", '{"cell": 12}'),
        ("相関は 0.43 でした。", '{"r": 0.4312}'),
    ],
)
def test_a_result_in_another_form_is_a_source(reply, result):
    # Arrange
    # Act
    missing = _missing(reply, result)
    # Assert
    assert missing == []


@pytest.mark.guards(defect="a bare 1 in the instructions passed as 1.35's source")
def test_a_coarser_number_somewhere_is_no_source():
    # Arrange
    system = "Give 1 answer with at most 3 digits."
    # Act
    missing = _missing(
        "8月は1.07倍、9月は1.35倍です。", '{"rows": [1.07, 1.09]}', system=system
    )
    # Assert
    assert missing == ["1.35倍"]


@pytest.mark.parametrize(
    "reply, result",
    [
        ("約1.1倍です。", '{"r": 1.07}'),
        ("1.10倍です。", '{"r": 1.1}'),
        ("| 販売額（百万円） | 38,300 |", '{"text": "383億円"}'),
    ],
    ids=["rounded", "a zero more", "in full, in another scale"],
)
def test_a_value_as_exact_as_its_source_is_left_alone(reply, result):
    # Arrange
    # Act
    missing = _missing(reply, result, ask="教えて", system="助手です。")
    # Assert
    assert missing == []


@pytest.mark.parametrize(
    "reply",
    ["9月は1.35倍です。", "資料によると、9月は98,765台です。"],
    ids=["one value", "said to be read"],
)
def test_values_may_come_from_an_attached_image(reply):
    # Arrange
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}
    question = [{"type": "text", "text": "この表を読んで"}, image]
    # Act
    missing = _missing(reply, ask=question)
    # Assert
    assert missing == []


@pytest.mark.parametrize(
    "reply",
    [
        "1万3,790台と383億円があります。二つの伸びは＋4.3%と＋1.2%で、差は3.1%です。",
        "`x = 4711.5` と https://example.org/report-98765.pdf を見てください。",
        "2025 と 2026 を比べ、v10 の 3 件を 5 ページにまとめました。",
    ],
    ids=["calculated", "code and address", "names no value"],
)
def test_what_claims_no_new_value_is_left_alone(reply):
    # Arrange
    # Act
    missing = _missing(reply)
    # Assert
    assert missing == []


def test_general_knowledge_is_not_checked_without_data():
    # Arrange
    # Act
    missing = _missing(
        "水は100℃で沸騰し、1,500人の標本が目安です。", ask="教えて", system="助手です。"
    )
    # Assert
    assert missing == []


def test_the_model_is_asked_about_it_once():
    # Arrange
    gate = FinishGate(_messages(), [])
    reply = "データでは 98,765台です。"
    first = gate.may_refuse(gate.unmet(reply))
    # Act
    gate.continuation(reply, gate.unmet(reply))
    # Assert
    assert (first, gate.may_refuse(gate.unmet(reply))) == (True, False)


def test_the_reader_sees_which_numbers_have_no_source():
    # Arrange
    gate = FinishGate(_messages(), [])
    reply = "データでは 98,765台です。"
    # Act
    shown = gate.shown(reply, [UNSOURCED_NUMBERS], "en")
    # Assert
    assert shown == f"{reply}\n\nNumbers without a source found: 98,765台"
