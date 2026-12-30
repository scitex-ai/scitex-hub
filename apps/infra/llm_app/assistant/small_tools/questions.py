"""Questions with digits in them: which ask where a number comes from, which are
about the result that is there, and which are neither.

An engineer asked on 2026-12-25 whether the specimens B-05 and B-14 were in the
calculation, and read "It is not known where 05 comes from". Digits in a name, a
date, a table's number or 「5 % 水準」 are no numbers to trace.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

#: A number as it is written, not the digits of a name (B-05, sample_3, x2).
NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.．])(?<![A-Za-z0-9][-‐－])\d+(?:[.,]\d+)*(?![A-Za-z]?\d|[Dx]\b)"
)
#: Digits that are no number at all: dates, times, versions.
_NO_NUMBERS = re.compile(
    r"\d{1,4}[-/]\d{1,2}[-/]\d{1,4}|\d{1,2}/\d{1,2}|\d{1,2}:\d{2}|\d+\.\d+\.\d+"
)
_NUMBERED = re.compile(
    r"(?:表|図|式|第|章|節|番号|手順|仮説|実験|\b(?:tables?|figures?|figs?\.?|eqs?\.?|sections?"
    r"|steps?|versions?|chapters?|experiments?|no\.?|v))\s*$",
    re.IGNORECASE,
)
_COUNTED = re.compile(
    r"\s*(?:年|月|日|時(?!間)|行目|列目|番目|枚目|回目|つ目|つ|ページ|章|節|群|グループ|条件|代"
    r"|種類|水準|[%％]\s*(?:水準|信頼|有意)|パーセント\s*(?:水準|信頼)"
    r"|(?:st|nd|rd|th)\b|[ -]?(?:way|sided|tailed|groups?|rows?|columns?|pages?|level)\b"
    r"|\s*%\s*(?:level|confidence|CI))",
    re.IGNORECASE,
)
_PEOPLE = re.compile(r"\s*(?:人|名|例|匹|個|本|件|people|participants|samples)", re.I)

_ORIGIN = re.compile(
    r"どこから(?:来|き|出|で|取|計算|の(?:数|値)|(?=[?？。、\s]|$))|どこの(?:数|値)|どうやって(?:出|計算|求|算)"
    r"|出どころ|出所|由来"
    r"|\bwhere\b[^?\n]{0,40}\b(?:from|get|got)\b|\b(?:source|origin) of\b",
    re.IGNORECASE,
)
#: 「根拠」 alone may be about a sentence: only of a number that is pointed at.
_PROOF = re.compile(r"根拠|証拠|\bevidence\b", re.IGNORECASE)
_THE_NUMBER = re.compile(r"数字|数値|値|この\s*\d|その\s*\d|\bnumber\b|\bthis \d", re.I)


def traceable(text: str) -> list[str]:
    """The numbers of *text* that somebody may have calculated, each once."""
    text = _NO_NUMBERS.sub(" ", text or "")
    found = []
    for match in NUMBER.finditer(text):
        after = text[match.end() :]
        if _NUMBERED.search(text[: match.start()]) or _COUNTED.match(after):
            continue
        if _PEOPLE.match(after) and not re.search(r"数字|数値|値|\bnumber", text):
            continue
        found.append(match[0])
    return list(dict.fromkeys(found))


def asks_origin(text: str) -> bool:
    """Whether *text* clearly asks where a number comes from."""
    if not traceable(text):
        return False
    if _ORIGIN.search(text):
        return True
    return bool(_PROOF.search(text) and _THE_NUMBER.search(text))


# --------------------------------------------------------- about the result

ROWS, TEST, WHY, MEANS, FOUND = "rows", "test", "why", "means", "found"
_TOPICS = {
    ROWS: r"計算に(?:入|含|使)|(?:行|人|値|データ|サンプル|標本|試料|試験片)[^。？?\n]{0,10}"
    r"(?:使|用い)(?:った|わな|われ|って)|除(?:い|外)"
    r"|欠損|欠測|抜けて|外れ値|何行|行数|\bexclu|\bleft out\b|\bmissing\b|\boutlier|\bincluded\b"
    r"|\bhow many (?:rows|people|samples)\b|何人|人数|何個|サンプルサイズ|\bsample size\b",
    WHY: r"(?:なぜ|どうして|なんで|理由)[^。？?\n]{0,20}検定|検定[^。？?\n]{0,16}(?:理由|なぜ|選んだ)"
    r"|\bwhy\b[^.?\n]{0,30}\btest\b",
    TEST: r"(?:どの|何の|なんの|どんな)検定|検定(?:名|方法|手法)?(?:は|って)\s*(?:何|なに|どれ|どんな)"
    r"|\b(?:which|what) (?:statistical )?test\b",
    MEANS: r"平均|中央値|標準偏差|ばらつき|\bmeans?\b|\bmedian|\bstandard deviation\b|\bSD\b",
    FOUND: r"有意|p\s*値|効果量|差(?:は|が|って|の大きさ)|(?:どちら|どっち)(?:の|が)|(?:本当に|やっぱり)"
    r"[^。？?\n]{0,8}(?:高|低|強|大き|小さ|速|遅|長|短)|\bsignificant|\bp[- ]?value|\beffect size"
    r"|\bdifference\b|\bwhich (?:one|group)\b",
}
_TOPIC = {name: re.compile(words, re.IGNORECASE) for name, words in _TOPICS.items()}
_ASKS = re.compile(
    r"[?？]|ですか|ますか|でしょうか|のか|かな|教えて|知りたい|見せて|いくつ|どれ|なぜ|どうして"
    r"|^\s*(?:what|which|why|how|is|are|was|were|did|do|does)\b",
    re.IGNORECASE,
)
#: 「p値とは何ですか」 asks for a lesson, not for this result.
_LESSON = re.compile(
    r"とは|って(?:何|なに|どういう)|の?意味|の違い|仮定|前提|一般に|ふつう|普通|勉強|解説|説明"
    r"|べき|\bwhat (?:is|are) (?:an? |the )?(?:p[- ]?value|mean|median|effect|test|t-test)s?\b"
    r"|\bmeans? by\b|\bdoes [^.?\n]{0,30} mean\b|\bin general\b|\bexplain\b|\bshould I\b",
    re.IGNORECASE,
)
#: Work to be done now, unlike 「計算はやり直さなくていい」.
_ORDER = re.compile(
    r"(?:比べ(?:直し)?|比較し|検定し|計算し(?:直し)?|やり直し|描い|描き直し|作っ|作り直し|書い|入れ|外し"
    r"|除い|除外し|抜い|使っ)て(?:ください|下さい|くださ|くれ|ほしい|もらえ|ね|よ)?(?:$|[\s。、！!，,.])"
    r"|お願い|\b(?:please )?(?:compare|recalculate|redo|draw|make|write|exclude|remove)\b",
    re.IGNORECASE,
)


def orders_work(text: str) -> bool:
    return bool(_ORDER.search(text or ""))


def topics_of(text: str, row_names=()) -> list[str]:
    """What *text* asks about the result that is there; [] = nothing of it.

    *row_names*: those of the message that are rows of the table.
    """
    text = text or ""
    if orders_work(text) or not _ASKS.search(text):
        return []
    if row_names:
        return [ROWS]
    if _LESSON.search(text):
        return []
    return [name for name, words in _TOPIC.items() if words.search(text)]


_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*[-_‐]?\d+[A-Za-z0-9]*|[A-Za-z]+-[A-Za-z0-9]+")


def rows_named(text: str, table: Path) -> dict[str, int]:
    """``{name: line}`` of the rows of a CSV that *text* names (B-05)."""
    names = set(_NAME.findall(text or ""))
    if not names or table.suffix.lower() not in (".csv", ".tsv"):
        return {}
    try:
        raw = table.read_bytes()[:5_000_000]
    except OSError:
        return {}
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("cp932", errors="ignore")
    mark = "\t" if table.suffix.lower() == ".tsv" else ","
    found: dict[str, list[int]] = {}
    for line, row in enumerate(csv.reader(io.StringIO(content), delimiter=mark), 1):
        for cell in row if line > 1 else ():
            if cell.strip() in names:
                found.setdefault(cell.strip(), []).append(line)
    # A group's name stands in many rows: it is no row.
    return {name: lines[0] for name, lines in found.items() if len(lines) == 1}


# EOF
