"""The parts of the small toolbox that need no AI, no database and no run."""

import json
from pathlib import Path

import pytest
from django.utils import translation

from apps.infra.llm_app.assistant.small_tools import (
    clip,
    kept_back,
    origin_words,
    request,
    results_paragraph,
    typed_data,
    undo,
    words,
)
from apps.infra.llm_app.assistant.small_tools.english import word_for
from apps.workspace.writer_app.assistant_actions import _first_error, _outcome

RESULT = {
    "table": "times.csv",
    "value": "反応時間",
    "paired": False,
    "difference": 70.2,
    "groups": [{"id": "g1", "name": "統制"}, {"id": "g2", "name": "睡眠不足"}],
    "test": {"name": "Welch's t-test", "symbol": "t", "effect_name": "Cohen's d"},
}
VALUES = {
    "g1_n": 20,
    "g1_mean": 518.9,
    "g1_sd": 52.1,
    "g2_n": 20,
    "g2_mean": 589.1,
    "g2_sd": 63.3,
    "difference": 70.2,
    "statistic": 3.83,
    "df": 36.66,
    "effect": 1.21,
}
CLAIMS = {f"times_{k}": {"value": {"value": v}} for k, v in VALUES.items()}
CLAIMS["times_p"] = {"value": {"value": 0.000486, "template": "< .001"}}
WORDS = {"反応時間": "reaction time", "統制": "control", "睡眠不足": "sleep-deprived"}


@pytest.mark.parametrize(
    ("message", "kinds"),
    [
        ("この表を2グループで比べて、図もお願い", ["compare"]),
        ("結果を論文に書いて", ["write"]),
        ("PDFで見せて", ["pdf"]),
        ("この589.1ってどこから来た数字？", ["origin"]),
        ("比べて、論文に書いて、PDFで見せて", ["compare", "write", "pdf"]),
        ("平均589.1ってどこから来た数字？証拠見せて", ["origin"]),
        ("こんにちは", []),
        ("先行研究を比較して", []),
        ("この論文に書いてある方法をまとめて", []),
        ("このPDFを要約して", []),
        ("論文のはじめにを書いて", []),
        ("論文の考察を書いて", []),
        ("同じ人なので比べ直して", ["compare"]),
        ("論文の結果の章に段落を書いて入れて", ["write"]),
        ("この表、2つのグループを比べて。差があるか知りたい。図も作って", ["compare"]),
        ("2つの表を比べて", ["compare"]),
        ("Write the results into the paper", ["write"]),
    ],
)
def test_a_message_says_what_it_asks_for(message, kinds):
    # Arrange
    # Act
    found = request.kinds_of(message)
    # Assert
    assert found == kinds


@pytest.mark.parametrize(
    ("message", "asked"),
    [
        ("結果を論文に書いて", True),
        ("図もお願い", True),
        ("2つのグループを比べてもらえますか", True),
        ("論文の書き方を教えて", False),
        ("グラフって何？", False),
    ],
)
def test_a_question_about_a_thing_is_no_order_to_do_it(message, asked):
    # Arrange
    # Act
    found = request.asks_to_do(message)
    # Assert
    assert found is asked


def test_only_the_persons_words_make_the_groups_the_same_people():
    # Arrange
    said = ["前後で比べて", "同じ人を2回測りました", "2グループで比べて", "a paired test"]
    # Act
    found = [request.says_same_people(text) for text in said]
    # Assert
    assert found == [True, True, False, True]


def test_the_paragraph_is_made_of_registered_numbers():
    # Arrange
    # Act
    text, _used = results_paragraph.paragraph("times", RESULT, CLAIMS, WORDS)
    # Assert
    assert results_paragraph.as_read(text, CLAIMS) == (
        "Reaction time was compared between the groups control ($n$ = 20, "
        "$M$ = 518.9, $SD$ = 52.1) and sleep-deprived ($n$ = 20, $M$ = 589.1, "
        "$SD$ = 63.3) with Welch's t-test. The mean of sleep-deprived was 70.2 "
        "higher than that of control, a statistically significant difference "
        "($t$(36.66) = 3.83, $p$ < .001, $d$ = 1.21)."
    )


def test_a_number_without_a_claim_stops_the_paragraph():
    # Arrange
    claims = {k: v for k, v in CLAIMS.items() if k != "times_g2_mean"}
    # Act
    # Assert
    with pytest.raises(results_paragraph.NotRegistered):
        results_paragraph.paragraph("times", RESULT, claims, WORDS)


def test_a_word_that_brings_a_number_is_not_taken():
    # Arrange
    given = {**WORDS, "統制": "control of 25"}
    # Act
    # Assert
    with pytest.raises(results_paragraph.WordsMissing):
        results_paragraph.words_for(RESULT, given)


def test_the_persons_own_sentence_may_hold_only_his_numbers():
    # Arrange
    # Act
    # Assert
    with pytest.raises(results_paragraph.NotRegistered):
        results_paragraph.given_paragraph("The mean was 12.5.", "the mean was 12.4")


def test_the_persons_own_numbers_are_marked_as_his():
    # Arrange
    said = "The mean was 12.4."
    # Act
    text = results_paragraph.given_paragraph(said, said)
    # Assert
    assert text == "The mean was 12.4. (Values given by the author, not calculated.)"


def test_writing_twice_leaves_one_paragraph():
    # Arrange
    section = "\\section{Results}\n\nMine.\n\n%%%% EOF\n"
    once = results_paragraph.with_block(
        section, "t", results_paragraph.block("t", "Old.")
    )
    # Act
    twice = results_paragraph.with_block(
        once, "t", results_paragraph.block("t", "New.")
    )
    # Assert
    assert ("Old." in twice, twice.count("New."), "Mine." in twice) == (False, 1, True)


def test_taking_the_paragraph_out_leaves_the_authors_text():
    # Arrange
    section = "\\section{Results}\n\nMine.\n\n%%%% EOF\n"
    block = results_paragraph.block("t", "New.")
    # Act
    after = results_paragraph.without_block(
        results_paragraph.with_block(section, "t", block), "t"
    )
    # Assert
    assert after.split() == section.split()


@pytest.mark.parametrize(
    ("message", "asked"),
    [
        ("やっぱり戻して", True),
        ("元に戻して", True),
        ("put it back", True),
        ("さっきのファイルを戻して", False),
        ("結果を論文に書いて", False),
    ],
)
def test_a_wish_to_have_it_back_is_understood(message, asked):
    # Arrange
    # Act
    found = undo.asked_for(message)
    # Assert
    assert found is asked


def test_a_removed_paragraph_comes_back_and_the_authors_text_stays():
    # Arrange
    section = "\\section{Results}\n\nMine.\n\n%%%% EOF\n"
    whole = results_paragraph.with_block(
        section, "t", results_paragraph.block("t", "Ours.", ["t_p"])
    )
    kept = results_paragraph.blocks(whole)
    since = results_paragraph.without_block(whole, "t").replace("Mine.", "Mine, longer.")
    # Act
    back = undo.as_before(since, kept)
    # Assert
    assert ("Ours." in back, "Mine, longer." in back, back.count("% >>>")) == (
        True,
        True,
        1,
    )


def test_undoing_the_first_paragraph_takes_it_out():
    # Arrange
    whole = results_paragraph.with_block(
        "\\section{Results}\n", "t", results_paragraph.block("t", "Ours.")
    )
    # Act
    back = undo.as_before(whole, {})
    # Assert
    assert "Ours." not in back


def test_an_answer_does_not_claim_a_change_that_did_not_happen():
    # Arrange
    done = {
        "file": "results.tex",
        "text": "The same.",
        "values": [],
        "language": "en",
        "changed": False,
        "asked_language": "ja",
    }
    # Act
    with translation.override("ja"):
        said = words.written(done, str)
    # Assert
    assert (
        said.startswith("このサイトでは、まだ論文を日本語で組めません。"),
        "何も変えていません" in said,
        "書きました" in said,
    ) == (True, True, False)


def test_typed_groups_are_read_digit_by_digit():
    # Arrange
    message = "反応時間(ms)。統制 20人: 562 568 419 睡眠不足 20人: 588 685 675 で比べて"
    # Act
    rows = typed_data.rows_of(message)
    # Assert
    assert rows == [
        ["group", "value"],
        *(["統制", v] for v in ("562", "568", "419")),
        *(["睡眠不足", v] for v in ("588", "685", "675")),
    ]


def test_pasted_rows_are_a_table():
    # Arrange
    rows = ["id,group,ms", "1,a,3", "2,a,4", "3,b,5", "4,b,6"]
    # Act
    found = typed_data.rows_of("中身これ\n" + "\n".join(rows))
    # Assert
    assert [",".join(r) for r in found] == rows


def test_a_sentence_with_results_is_no_table():
    # Arrange
    said = (
        "統制 平均518.9 SD52.1、睡眠不足 平均589.1 SD63.3、各20人、t(38)=3.83, p<.001"
    )
    # Act
    rows = typed_data.rows_of(said)
    # Assert
    assert rows == []


def test_the_pane_writes_attached_files_as_the_server_reads_them():
    # Arrange
    source = Path("static/shared/ts/components/_global-ai-chat/attachments.ts")
    # Act
    written = (Path(__file__).parents[3] / source).read_text(encoding="utf-8")
    # Assert
    assert clip.HEAD.strip() in written


@pytest.mark.parametrize(
    ("second", "name"), [("a,1\n", "hannou.csv"), ("a,2\n", "hannou_1.csv")]
)
def test_the_same_file_added_again_keeps_its_name(tmp_path, second, name):
    # Arrange: the upload of the second one is called hannou_1.csv.
    (tmp_path / "hannou.csv").write_text("a,1\n")
    (tmp_path / "hannou_1.csv").write_text(second)
    folder = tmp_path / "data"
    folder.mkdir()
    # Act
    target, _there = clip._free_name(folder, tmp_path / "hannou_1.csv")
    # Assert
    assert target.name == name


def test_the_persons_words_and_the_paths_are_told_apart():
    # Arrange
    prompt = f"比べて\n\n{clip.HEAD}- /srv/a.csv\n- /srv/b.csv"
    # Act
    found = clip.split(prompt)
    # Assert
    assert found == ("比べて", ["/srv/a.csv", "/srv/b.csv"])


def test_a_word_the_person_gives_goes_before_the_others():
    # Arrange
    message = "統制は baseline にして"
    # Act
    word = word_for("統制", "control", message)
    # Assert
    assert word == "baseline"


class _Ai:
    def __init__(self, clearance):
        self.clearance = clearance


@pytest.mark.parametrize("cut", [slice(0, 40), slice(-40, None)])
def test_a_kept_back_answer_stays_back_when_it_was_cut(cut):
    # Arrange
    answer = kept_back.signed("統制の平均は 518.9 です。" * 20)
    # Act
    history = kept_back.for_history([{"text": answer[cut]}], _Ai("public"))
    # Assert
    assert history == [{"text": kept_back.NOTE}]


def test_an_ai_that_may_receive_everything_gets_the_answer():
    # Arrange
    from apps.infra.project_app.services.grades import highest

    item = {"text": kept_back.signed("518.9")}
    # Act
    history = kept_back.for_history([item], _Ai(highest()))
    # Assert
    assert history == [{"text": "518.9"}]


def _match(**more) -> dict:
    return {
        "claim_id": "times_g2_mean",
        "stated_text": "589.1",
        "location": {"label": "results.tex:7"},
        "source": {
            "file": "results/times.json",
            "locator": {"value": {"pointer": "/groups/1/mean"}},
            "value": {"value": 589.1},
        },
        "run": "2026Y_x",
        "script": "scripts/compare_groups.py",
        "state": "supported",
        "reason": "",
        **more,
    }


def test_the_origin_names_file_script_and_check():
    # Arrange
    answer = {"known": True, "matches": [_match()]}
    # Act
    with translation.override("en"):
        text = origin_words.origin_of("589.1", answer)
    # Assert
    assert text.replace("\\", "") == (
        "589.1 is registered from the file results/times.json. Checked now: it "
        "agrees with the calculated result.\n\nFor checking:\n"
        "- results file: results/times.json (/groups/1/mean)\n"
        "- script: scripts/compare_groups.py\n- record: 2026Y_x\n"
        "- in your text: results.tex:7"
    )


def test_the_origin_says_first_what_the_number_is():
    # Arrange: a run at 16:28 UTC is 1:28 of the next day for her.
    match = _match(run="2026Y-12M-24D-16h28m26s_G2HY")
    groups = [{"name": "control", "n": 20}, {"name": "sleep_loss", "n": 20}]
    result = {"table": "data/hannou.csv", "value": "rt_ms", "groups": groups}
    # Act
    with translation.override("ja"):
        text = origin_words.origin_of(
            "589.1",
            {"known": True, "matches": [match]},
            results=[{"name": "times", "result": result}],
            zone="Asia/Tokyo",
            paper="/apps/live-paper/?project=a%2Fb",
        ).replace("\\", "")
    # Assert
    assert (text.splitlines()[0], "- 計算した日時: 2026-12-25 01:28" in text) == (
        "589.1 は、あなたの表 hannou.csv の「sleep_loss」20 行の「rt_ms」の平均です。いま"
        "確かめたところ、計算結果と一致しています。[論文の中で見る]"
        "(/apps/live-paper/?project=a%2Fb#claim-times_g2_mean)。",
        True,
    )


def test_a_wrong_number_is_said_to_be_registered_and_wrong():
    # Arrange
    source = {"file": "results/times.json", "locator": None, "value": 554.0}
    wrong = _match(state="not_supported", source=source)
    # Act
    with translation.override("en"):
        text = origin_words.origin_of("589.1", {"known": True, "matches": [wrong]})
    # Assert
    assert (
        "registered from the file" in text,
        "does not agree" in text,
        "The result says 554.0" in text,
        "it agrees" in text,
    ) == (True, True, True, False)


def test_a_number_registered_twice_lists_both():
    # Arrange
    answer = {"known": True, "matches": [_match(), _match(claim_id="other")]}
    # Act
    with translation.override("en"):
        text = origin_words.origin_of("20", answer)
    # Assert
    assert text.count("- 20 is registered from") == 2


def test_an_unknown_number_gets_one_sentence_and_nothing_else():
    # Arrange
    answer = {"known": False, "matches": []}
    # Act
    with translation.override("ja"):
        text = origin_words.origin_of("589.1", answer)
    # Assert
    assert text == "589.1 がどこから来たかは分かりません。"


def test_the_first_real_error_of_a_compile_is_one_line():
    # Arrange
    result = {
        "stdout": "Config OK\n\x1b[31mUnknown option: --color-mode\x1b[0m\nUsage: x"
    }
    # Act
    said = _first_error(result)
    # Assert
    assert said == "Unknown option: --color-mode"


def test_latex_says_its_own_error_first():
    # Arrange
    log = ["Some package not found, trying on", "! Undefined control sequence.", "l.7"]
    # Act
    said = _first_error({}, log)
    # Assert
    assert said == "Undefined control sequence."


def test_a_compile_without_a_pdf_has_failed():
    # Arrange
    result = {"success": True, "stdout": "Unknown option: --color-mode\nUsage: ..."}
    # Act
    told = _outcome("completed", result, [], made=False)
    # Assert
    assert told == {"ok": False, "error": "Unknown option: --color-mode"}


def test_a_compile_with_its_pdf_is_done():
    # Arrange
    result = {"success": True, "output_pdf": "/apps/writer/x.pdf"}
    # Act
    told = _outcome("completed", result, [], made=True)
    # Assert
    assert (told["ok"], told["pdf"]) == (True, "/apps/writer/x.pdf")


def test_the_two_movable_parts_know_nothing_of_the_hub():
    # Arrange
    folder = Path(results_paragraph.__file__).parent
    parts = [folder / "results_paragraph.py", *(folder / "payload").glob("*.py")]
    # Act
    text = json.dumps([p.read_text(encoding="utf-8") for p in parts])
    # Assert
    assert [w for w in ("apps.infra", "django", "from .") if w in text] == []


# EOF
