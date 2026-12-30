"""What a message to a small model asks for, and the files it is about.

A free model with a limit of a few thousand tokens a minute cannot choose among
two hundred tools. The four things a first piece of research needs are found in
the message itself, by its words; then only the tools for them are offered.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import questions, typed_data

COMPARE, WRITE, PDF, ORIGIN = "compare", "write", "pdf", "origin"
#: The person's own names and language; read by ``shown_names``, not by words here.
NAMES = "names"
#: 「戻して」 after a change of the paper (``undo``).
BACK = "back"
#: Title and authors of the paper (``front_matter``).
FRONT = "front"
#: A question about the result that is there (``questions``).
ABOUT = "about"

_KINDS = {
    COMPARE: re.compile(
        r"比べ|比較|検定|有意|差[がはをのも]|違い[がはを]|グループ|(?<![意地指合系企])図[もをに]|グラフ"
        r"|\bcompar|\bt[- ]?test|\bdifferen(?:ce|t) (?:between|of)|\bplot\b|\bfigure\b|\bgroups\b",
        re.IGNORECASE,
    ),
    WRITE: re.compile(
        r"(?:論文|原稿|本文|結果の(?:ところ|章|節|部分|セクション))[^。？?\n]{0,20}?"
        r"(?:書(?!いてあ|いてい|いた|かれ|き方|く)|入れ|載せ|追加し|足し|消し|取り消)"
        r"|(?:書|入れ|載せ|追加し)[^。？?\n]{0,12}(?:論文|原稿)"
        r"|段落[^。？?\n]{0,12}(?:書|入れ|消|取り消)"
        r"|\b(?:write|put|add|remove)\b[^.?\n]{0,40}\b(?:paper|manuscript|results section)\b",
        re.IGNORECASE,
    ),
    PDF: re.compile(r"(?<![A-Za-z.])PDF(?![A-Za-z])|ＰＤＦ", re.IGNORECASE),
}
#: 「図は PNG か PDF で保存して」 is about the figure's file, not about the paper.
_FIGURE_FILE = re.compile(
    r"PNG.{0,8}PDF|PDF.{0,8}PNG|(?:図|グラフ|\b(?:figure|plot))[^。．.\n]{0,20}(?:PDF|ＰＤＦ)"
    r"|(?:PDF|ＰＤＦ)\s*(?:形式|で保存|に保存|ファイルで)",
    re.IGNORECASE,
)
_PAPER = re.compile(r"論文|原稿|\b(?:paper|manuscript)\b", re.IGNORECASE)
#: 「比べて」 alone may mean two papers: the message, or its files, name data too.
_DATA = re.compile(
    r"表|グループ|群|同じ人|same people|csv|xlsx?|エクセル|excel|データ|ファイル|検定|平均|有意|値|結果"
    r"|\btables?\b|\bgroups?\b|\bdata\b|\bt[- ]?test\b|\bmeans?\b",
    re.IGNORECASE,
)
#: Somebody else's text to be read, not the person's paper to be made.
_READING = re.compile(
    r"要約|翻訳|読んで|読み取|先行研究|文献|参考論文|他の論文|\bsummar|\btranslat|\bread\b",
    re.IGNORECASE,
)
#: Another part of the paper than the results: a text the person thinks of.
_OTHER_PART = re.compile(
    r"はじめに|序論|緒言|イントロ|背景|方法|手法|考察|結論|まとめ|要旨|抄録|アブスト|タイトル|題名|謝辞|キャプション"
    r"|\b(?:introduction|background|methods?|discussion|conclusions?|abstract|title)\b",
    re.IGNORECASE,
)
#: The message asks to do it, and does not only ask about it.
_DO_IT = re.compile(
    r"お願い|(?<!教え)(?:て|で)(?:ください|くださ|下さ|くれ|ほしい|欲しい|もらえ|よ|ね)?"
    r"(?=$|[\s。、！!，,.])|(?:見|比べ|書き|作り|出し|入れ|知り)たい"
    r"|(?:て|で)もらえ(?:ます|ません|ない|る)|だけでいい"
    r"|\b(?:please|compare|make|show|write|put|add|draw|give|create)\b",
    re.IGNORECASE,
)
_REMOVE = re.compile(
    r"消し|消去|取り消|取り除|削除|\bremove\b|\bdelete\b|\btake\b[^.?\n]{0,30}\bout\b",
    re.IGNORECASE,
)
_SAME_PEOPLE = re.compile(
    r"同じ人|同一(?:人物|の人|被験者|参加者)|対応の?ある|くり返し|繰り返し|前後"
    r"|\bsame (?:people|participants|subjects|persons)\b|\bpaired\b|\brepeated\b",
    re.IGNORECASE,
)
#: A table the tools read, and folders whose tables are not the person's data.
TABLES = (".csv", ".tsv", ".xlsx", ".xls")
_NOT_DATA = {"results", "figures", "config", "node_modules", "scitex", "downloads"}
#: The example of a new project: compared only when the message names the file.
_SAMPLE = "data/sample.csv"
MAX_LOOKED_AT = 3000


def kinds_of(message: str) -> list[str]:
    """Which of the four things *message* asks for, in the order they are done."""
    text = message or ""
    if _READING.search(text):
        return []
    if questions.asks_origin(text):
        # "Where does this 589.1 come from?" names what it asks about.
        return [ORIGIN]
    found = [kind for kind, words in _KINDS.items() if words.search(text)]
    if PDF in found and _FIGURE_FILE.search(text) and not _PAPER.search(text):
        found.remove(PDF)
    drawn = re.search(r"比べ|比較|compar", text, re.I) and re.search(
        r"図|グラフ|\b(?:figure|plot|graph)", text, re.I
    )
    data = drawn or _DATA.search(text) or typed_data.rows_of(text) or len(found) > 1
    if COMPARE in found and not data:
        found.remove(COMPARE)
    if WRITE in found and _OTHER_PART.search(text) and "結果" not in text:
        found.remove(WRITE)
    return found


def asks_to_do(message: str) -> bool:
    """Whether *message* asks for work, unlike 「論文の書き方を教えて」."""
    return bool(_DO_IT.search(message or ""))


def reads_a_text(message: str) -> bool:
    """Whether the message is about somebody else's text (要約, 翻訳, 文献)."""
    return bool(_READING.search(message or ""))


def asks_to_remove(message: str) -> bool:
    """Whether the paragraph is to be taken out of the paper, not written."""
    return bool(_REMOVE.search(message or ""))


def says_same_people(message: str) -> bool:
    """Whether the person says that the groups are the same people."""
    return bool(_SAME_PEOPLE.search(message or ""))


def numbers_in(text: str) -> list[str]:
    """The numbers of *text* as written, each once."""
    return list(dict.fromkeys(questions.NUMBER.findall(text or "")))


def tables_in(root: Path) -> list[str]:
    """The project's tables, the newest first; the example of a new project last."""
    found, looked = [], 0
    for folder, folders, files in os.walk(root):
        here = Path(folder).relative_to(root)
        folders[:] = [
            name
            for name in sorted(folders)
            if not name.startswith((".", "__"))
            and not name.endswith("_out")
            and not (not here.parts and name in _NOT_DATA)
        ]
        if len(here.parts) >= 4:
            folders[:] = []
        for name in files:
            looked += 1
            path = Path(folder) / name
            if name.lower().endswith(TABLES) and not path.is_symlink():
                found.append((here / name).as_posix())
        if looked > MAX_LOOKED_AT:
            break
    found.sort(key=lambda p: (p == _SAMPLE, -(root / p).stat().st_mtime, p))
    return found


@dataclass
class SmallTurn:
    """One question to a small model: what it asks for, and what was done."""

    message: str = ""
    kinds: list[str] = field(default_factory=list)
    #: Project files added to this message with the paper clip.
    attached: list[str] = field(default_factory=list)
    done: set = field(default_factory=set)
    said: list[str] = field(default_factory=list)
    #: The answer holds the person's own material, which no outside AI got.
    kept_back: bool = False
    #: What it says about names and language (``shown_names.Wish``).
    wish: object = None
    #: The person's time zone, as his browser names it.
    time_zone: str = ""
    #: Title and authors it states (``front_matter.Front``).
    front: object = None
    #: What it asks about the result, and the rows it names (``questions``).
    topics: list[str] = field(default_factory=list)
    rows: dict = field(default_factory=dict)
    #: Said after the answer, whoever wrote it (a project was made).
    note: str = ""

    @classmethod
    def of(cls, message: str, **more) -> SmallTurn:
        return cls(message=message, kinds=kinds_of(message), **more)

    def table(self, root: Path, named: str = "") -> tuple[str, list[str]]:
        """``(the table meant, the tables to choose from)``; one of them empty."""
        if not self.attached and (typed := typed_data.save(root, self.message)):
            return typed, []
        tables = tables_in(root)
        if named:
            wanted = named.replace("\\", "/").strip().removeprefix("./")
            same = [t for t in tables if t == wanted or t.endswith("/" + wanted)]
            if len(same) == 1:
                return same[0], []
        spoken = [t for t in tables if Path(t).name in self.message]
        attached = [t for t in self.attached if t.lower().endswith(TABLES)]
        for some in (attached, spoken):
            if len(some) == 1:
                return some[0], []
        # The example of a new project is not "this table" of a person without one.
        own = [t for t in tables if t != _SAMPLE]
        return (own[0], []) if len(own) == 1 else ("", own)

    def say(self, kind: str, answer: str) -> None:
        """A step is over and *answer* is what the person reads of it."""
        self.done.add(kind)
        if answer and answer not in self.said:
            self.said.append(answer)

    def finished(self) -> bool:
        """Whether everything the message asks for has been done and said."""
        return bool(self.said) and set(self.kinds) <= self.done

    def text(self) -> str:
        return "\n\n".join(self.said)


# EOF
