"""Whether a reply presents its numbers as read from the project's material.

Dev, 2026-12-23: asked for the monthly values of a table in a registered
source, a model called no tool and answered 「一次資料から…抜き出しました」 with a
table of 13 invented values. number_check.py asks here whether the numbers of
such a reply are to be checked although nothing was read in the turn:

* the reply says it read, extracted or cites a source (:func:`claims_reading`);
* or it shows values as data, in rows or by date (:func:`shows_data`), and the
  question is about the project's material, or the values are dated and the
  reply does not say that they are examples or general knowledge.

General knowledge, examples, plans and sums over numbers the person typed are
free: a table of boiling points is nobody's data. Only words are looked at
here; which numbers have a source is number_check.py's part.
"""

from __future__ import annotations

import re

from scitex_sdk.numbers_in_text import Number, find_numbers

_NOUN = (
    r"(?:資料|ファイル|PDF|CSV|エクセル|Excel|シート|データ|統計|報告書|論文|文書"
    r"|アンケート|調査|原典|(?<![発代公])表(?![現示面情]))"
)
_EN_NOUN = (
    r"(?:files?|sources?|(?<!periodic )tables?|data(?:sets?)?|documents?|reports?|pdfs?"
    r"|csvs?|spreadsheets?|papers?|materials?|surveys?)"
)
_NOT_SO = r"(?![^。\n]{0,14}(?:ありません|ません|ない|なかった))"
#: The past of a Japanese verb stem, not as a question, a wish or a denial.
_PAST = (
    r"(?:(?:て(?:み|い|き|おき)?)?ました(?!か)|て[^。\n]{0,20}ました(?!か)"
    rf"|た(?![いらり]|ほうが|方が){_NOT_SO}|済み)"
)

#: Words by which a reply says its content comes out of a source.
_READ = re.compile(
    r"(?:抜き出し|抜粋し|抽出し|読み取[りっ]|読み出し|取り出し|引用し|転記し|書き起こし)"
    + _PAST
    + rf"|{_NOUN}(?:の[^。\n]{{0,20}})?(?:によると|によれば|に基づ|より作成|からの抜粋)"
    r"|[」』](?:によると|によれば|からの抜粋)"
    rf"|{_NOUN}に(?:は)?[^。\n]{{0,20}}(?:記載され|載って|書かれて)い(?:ます|る)"
    r"|(?:出典|出所)(?:[ 　]*[:：]|は[^。？?\n]+です)"
    r"|\b(?:i|we)(?:'ve| have)?\s+(?:\w+ly\s+|just\s+|now\s+)?"
    r"(?:extracted|pulled|retrieved|looked\s+up|read)\b"
    r"|\b(?:extracted|taken|read|pulled|retrieved)\s+(?:\w+ly\s+)?from\s+"
    rf"(?:the|your|this|that)\s+(?:[\w-]+\s+){{0,4}}?{_EN_NOUN}\b"
    r"|\b(?:according\s+to|based\s+on)\s+(?:the|your|this|that)\s+"
    rf"(?:[\w-]+\s+){{0,4}}?{_EN_NOUN}\b"
    rf"|\bthe\s+(?:[\w-]+\s+){{0,3}}?{_EN_NOUN}\s+(?:says?|shows?|states?|lists?|gives?)\b"
    r"|^[\s>*_#-]*sources?[*_]*\s*:",
    re.IGNORECASE | re.MULTILINE,
)
#: The same said in a denial ("the values were not read from the file").
_EN_DENIED = re.compile(
    r"\b(?:not|never|n't|nothing(?: was)?)\s+(?:\w+\s+){0,2}?"
    r"(?:extracted|taken|read|pulled|retrieved|looked\s+up)\b",
    re.IGNORECASE,
)
#: Work one can also do on numbers of the chat itself: a claim about a source
#: only when the question or the sentence names one.
_WORKED = (
    r"(?:(?:読み|読み込み|集計し|計算し|算出し|数え|調べ|確認し|確かめ|分析し|検索し)"
    + _PAST
    + r"|\b(?:i|we)(?:'ve| have)?\s+(?:\w+ly\s+|just\s+|now\s+)?"
    r"(?:calculated|computed|counted|tallied|checked|analy[sz]ed|summed|averaged)\b)"
)
_WORKED_ANYWHERE = re.compile(_WORKED, re.IGNORECASE)
_WORKED_ON_SOURCE = re.compile(
    rf"{_NOUN}[^。\n]{{0,40}}?{_WORKED}|{_WORKED}[^.\n]{{0,40}}?\b{_EN_NOUN}\b",
    re.IGNORECASE,
)

#: A question about the project's own material: a certain source, or reading one.
_MATERIAL = re.compile(
    r"(?:登録した|登録済みの|添付|アップロードした|保存した|プロジェクトの|手元の"
    rf"|こ(?:の|れらの)|その|いまの|今の|元の)[^。\n]{{0,24}}?{_NOUN}"
    rf"|{_NOUN}(?:から|の中|にある|に載|に書|を)[^。\n]{{0,30}}?"
    r"(?:抜[きい粋]|読|拾|取り出|抽出|集計|調べ|教え|見せ|示し|数え|計算)"
    r"|[\w-]+\.(?:csv|tsv|xlsx?|pdf|md|txt|json|docx?)\b"
    r"|\b(?:the|this|that|these|my|our|your)\s+(?:[\w-]+\s+){0,3}?"
    rf"{_EN_NOUN}\b",
    re.IGNORECASE,
)
#: The person asks for made-up numbers, for a plan, or how something is done.
_MADE_UP = re.compile(
    r"(?<![事症比特実])例(?:えば|を|として|の数|の表|[:：で])|サンプルの?(?:データ|値|数値|表)"
    r"|ダミー|架空|仮の|適当な(?:値|数|デ)"
    r"|(?:計画|予定|スケジュール|日程|見積|試算|予算|目標)[^。\n]{0,12}"
    r"(?:作|立て|考え|提案|組|案|して)"
    r"|(?:書き|作り|使い|読み|見|進め)方|手順|\bhow\s+(?:to|(?:do|can|should)\s+i)\b"
    r"|\b(?:examples?|dummy|made-up|mock|hypothetical|fictional|fake)\b"
    r"|\bsample\s+(?:data|values?|numbers?|table)\b"
    r"|\b(?:make|draft|create|write|propose|suggest|give|plan)\b[^.\n]{0,40}"
    r"\b(?:plan|schedule|timeline|budget|estimate|roadmap)\b",
    re.IGNORECASE,
)
#: The reply says itself that its values are examples or general knowledge.
_SAYS_NOT_READ = re.compile(
    r"例えば|たとえば|仮に|架空|ダミー|仮の|例示|(?:一般的な|私の|手持ちの)知識|一般知識"
    r"|学習(?:した)?(?:データ|内容)|読み取ったものではありません"
    r"|\bfor example\b|\be\.g\.|\bsuppose\b|\billustrat|\bgeneral knowledge\b"
    r"|\bfrom memory\b|\bmade-up\b|\bexample (?:values|numbers|data)\b",
    re.IGNORECASE,
)

#: Units of numbers that say how long, or how big a file is: no data value.
_NO_DATA_UNITS = re.compile(
    r"[かカヶヵケ箇]月|週間|時間|[KMGT]i?B|bytes?|m?s|sec(?:onds?)?|minutes?|hours?|days?"
    r"|weeks?|months?|years?|pages?|dpi|px|pt",
    re.IGNORECASE,
)
#: A date before a value; not 13か月.
_DATE = re.compile(
    r"[0-9０-９]{1,4}[ ]?(?:年|月)|[0-9]{4}[-/][0-9]{1,2}|四半期|\bQ[1-4]\b"
    r"|\b(?:19|20)[0-9]{2}\b"
    r"|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]{0,6}\b",
    re.IGNORECASE,
)
_IN_COLUMNS = re.compile(r"\||\t|[ 　]{2,}")
_SENTENCE = re.compile(r"[。.!?！？]\s*$")
#: From so many values on, rows or dated values are data and no remark.
_SERIES = 3
#: A row without columns ("October: 1.20") is short.
_ROW = 80


def is_data(number: Number) -> bool:
    """Whether a number with this unit can be a value of some data."""
    return number.kind == "value" and not _NO_DATA_UNITS.fullmatch(number.unit)


def typed_values(question: str) -> bool:
    """Whether the person's message itself holds the numbers to work on."""
    return sum(is_data(n) for n in find_numbers(question)) >= 2


def about_material(question: str) -> bool:
    """Whether the question is about a source of the project."""
    return bool(_MATERIAL.search(question))


def claims_reading(text: str, question: str) -> bool:
    """Whether the reply *text* says that it read or evaluated a source."""
    text = _EN_DENIED.sub("", text)
    if _READ.search(text):
        return True
    if typed_values(question):
        return False
    if about_material(question):
        return bool(_WORKED_ANYWHERE.search(text))
    return bool(_WORKED_ON_SOURCE.search(text))


def _dated(text: str, numbers: list[Number]) -> int:
    """How many of *numbers* follow a date of their own, in the same line."""
    found, before = 0, 0
    for number in numbers:
        begins = max(before, text.rfind("\n", 0, number.start) + 1)
        found += bool(_DATE.search(text, begins, number.start))
        before = number.end
    return found


def _in_rows(text: str, numbers: list[Number]) -> tuple[int, int]:
    """``(values, dates)`` that stand in the rows of a table or a list."""
    values = dates = at = 0
    for line in text.splitlines(keepends=True):
        end = at + len(line)
        short = len(line) <= _ROW and not _SENTENCE.search(line)
        if _IN_COLUMNS.search(line.strip()) or short:
            values += sum(at <= n.start < end for n in numbers)
            dates += len(_DATE.findall(line))
        at = end
    return values, dates


def shows_data(
    text: str, numbers: list[Number], question: str, *, dated_only: bool = False
) -> bool:
    """Whether *text* shows its *numbers* as data of the project's material;
    *dated_only*: as values by date, not as any other table."""
    if len(numbers) < _SERIES or _MADE_UP.search(question) or typed_values(question):
        return False
    values, dates = _in_rows(text, numbers)
    material = about_material(question)
    dated = _dated(text, numbers) >= _SERIES or min(values, dates) >= _SERIES
    if material:
        return dated or (values >= _SERIES and not dated_only)
    return dated and not _SAYS_NOT_READ.search(text)


# EOF
