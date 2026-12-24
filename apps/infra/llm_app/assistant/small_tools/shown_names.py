"""The person's own names for columns and groups, and the language of his paper.

People say it on the side: 「Rt_msって変だから反応時間（ミリ秒）にして」, 「control は
通常睡眠」, 「日本語がいいんだけど」. Such words are read here, without an AI, and
kept for the project in :data:`FILE`. The paragraph, the figure and the answers
use them; the data file and the registered numbers stay as they are.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import paper, request
from .english import translated
from .results_paragraph import names_in, same_digits

logger = logging.getLogger(__name__)

FILE = "config/shown_names.json"
JA, EN = "ja", "en"
MAX_LONG = 40
#: How much of a table is looked at for its names.
_MOST_BYTES, _MOST_ROWS, _MOST_GROUPS, _MOST_TABLES = 5_000_000, 500, 10, 3

_JAPANESE = re.compile(r"[ぁ-んァ-ヶ一-龯々]")
#: 「日本語で答えて」 is about the chat, not about the paper.
_TALK = r"(?!\s*(?:も|は)?\s*(?:答|返事|説明|話|教え|要約|チャット|会話|読))"
_IN_JAPANESE = re.compile(
    rf"日本語(?:で|に|が(?:いい|良い|よい)|版){_TALK}|\bin Japanese\b", re.IGNORECASE
)
_IN_ENGLISH = re.compile(
    rf"英語(?:で|に|が(?:いい|良い|よい)|版){_TALK}|\bin English\b", re.IGNORECASE
)

_OPEN, _CLOSE = "[「『“\"']?", "[」』”\"']?"
#: Reasons put between the name and the new one: 「って変だから」.
_WHY = r"(?:[^。\n、,「]{0,12}?(?:だから|から|ので|ため|くて|けど)、?\s*)?"
_THE_NAME = r"(?:(?:っていう|という)(?:名前|の)|の(?:名前|表示|列名|ところ))?"
_TURNED = re.compile(
    rf"\s*{_THE_NAME}(?:って|は|を|が|も)?\s*{_WHY}{_OPEN}"
    rf"(?P<to>[^「」『』“”\"。、,\n?？]{{1,{MAX_LONG}}}?){_CLOSE}\s*"
    r"(?:に(?:して|変え|直し|なおし|しと)|と(?:書い|呼ん|表示|表記|して)|って(?:書い|呼ん))"
)
#: 「control は通常睡眠」: only a plain noun, up to the end of the clause.
_NOUN = (
    r"(?:[A-Za-z][A-Za-z '/()-]*|(?:[A-Za-z0-9一-龯々ァ-ヶー・（）()/-]|の|あり|なし)+)"
)
_IS = re.compile(
    rf"\s*(?:は|=|＝|→|:|：)\s*{_OPEN}(?P<to>{_NOUN}){_CLOSE}\s*"
    r"(?:のこと|という意味)?(?:です|だよ|ね|で)?(?=[\s。、,，.]|$)"
)
_ENGLISH_AFTER = re.compile(
    r"\s+(?:should be|is called|means|as|to)\s+(?:called |written as |shown as )?"
    rf"{_OPEN}(?P<to>[A-Za-z][A-Za-z '/()-]*?){_CLOSE}(?=[.,;\n]| and |$)",
    re.IGNORECASE,
)
#: Words after 「は」 or 「を…に」 that say something else than a name.
_NO_NAME = re.compile(
    r"[をがへは]|て|から|まで"
    r"|^[\d０-９.,，%％]+$"  # 「B は 14 行ある」 is a count
    r"|^(?:縦軸|横軸|軸|基準|対照|平均|中央値|日本語|英語|ログ|対数|整数|小数|先|後|上|下|左|右"
    r"|不要|必要|正常|有意|重要|変|大丈夫|無関係|同じ|高|低|多|少|何|誰|どれ|どう|別|一緒|以下|以上"
    r"|OK|ok|NG|PDF|赤|青|黒|緑|白)|(?:図|表|グラフ|色|群間差)$"
)


@dataclass
class Wish:
    """What a message says about names and language."""

    names: dict[str, str] = field(default_factory=dict)
    language: str = ""
    #: New names that hold a number, which nobody calculated.
    refused: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.names or self.language or self.refused)


# -------------------------------------------------------------- the message


def writes_japanese(message: str) -> bool:
    return bool(_JAPANESE.search(message or ""))


def language_in(message: str) -> str:
    """The language *message* wants for the paper, the last one named; or ""."""
    found = [(m.start(), JA) for m in _IN_JAPANESE.finditer(message or "")]
    found += [(m.start(), EN) for m in _IN_ENGLISH.finditer(message or "")]
    return max(found)[1] if found else ""


def _pattern(name: str) -> re.Pattern:
    written = re.escape(name).replace("_", "[_ ]")
    if name.isascii():
        written = rf"(?<![A-Za-z0-9_]){written}(?![A-Za-z0-9_])"
    return re.compile(f"{_OPEN}{written}{_CLOSE}", re.IGNORECASE)


#: A name goes on: 「合金」 in 「合金A」 is not the column 「合金」.
_GOES_ON = re.compile(r"[A-Za-z0-9０-９ァ-ヶー一-龯々]")


def _new_name(message: str, name: str, taken: list) -> str:
    for found in _pattern(name).finditer(message):
        if any(start <= found.start() < end for start, end in taken):
            continue
        rest = message[found.end() :]
        if _GOES_ON.match(rest):
            continue
        for form in (_TURNED, _IS, _ENGLISH_AFTER):
            match = form.match(rest)
            to = " ".join(match["to"].split()) if match else ""
            if to and not _NO_NAME.search(to) and to.lower() != name.lower():
                taken.append((found.start(), found.end() + match.end()))
                return to
    return ""


def read(message: str, known: list[str]) -> Wish:
    """The names in *known* that *message* wants shown otherwise."""
    wish, text, taken = Wish(), message or "", []

    def place(name):  # as the sentence goes; of two at one place the longer
        found = _pattern(name).search(text)
        return (found.start() if found else len(text), -len(name))

    for name in sorted(known, key=place):
        if to := _new_name(text, name, taken):
            keep(wish, name, to)
    return wish


def keep(wish: Wish, name: str, to: str) -> None:
    """Take *to* for *name*, unless it brings a number into the paper."""
    if same_digits(to, name):
        wish.names[name] = to[:MAX_LONG]
    else:
        wish.refused.append(to[:MAX_LONG])


# ------------------------------------------------------- the project's names


def _names_of_table(path: Path) -> list[str]:
    """A table's columns, and the groups written in it."""
    if path.suffix.lower() not in (".csv", ".tsv") or path.is_symlink():
        return []
    if path.stat().st_size > _MOST_BYTES:
        return []
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp932", errors="ignore")
    mark = "\t" if path.suffix.lower() == ".tsv" else ","
    rows = [
        row
        for _, row in zip(
            range(_MOST_ROWS), csv.reader(io.StringIO(text), delimiter=mark)
        )
    ]
    if not rows:
        return []
    found = [cell.strip() for cell in rows[0]]
    for column in range(len(rows[0])):
        cells = {row[column].strip() for row in rows[1:] if len(row) > column} - {""}
        if len(cells) <= _MOST_GROUPS and not any(
            c.replace(".", "").isdigit() for c in cells
        ):
            found += sorted(cells)
    return found


def known(root: Path) -> list[str]:
    """The names a person can mean: of the last comparison and of the tables."""
    names: list[str] = []
    for made in paper.comparisons(root)[:1]:
        names += names_in(made["result"])
        names.append(made["result"].get("group") or "")
    for table in request.tables_in(root)[:_MOST_TABLES]:
        try:
            names += _names_of_table(root / table)
        except (OSError, csv.Error):
            logger.info("names of a table were not read", exc_info=True)
    return [n for n in dict.fromkeys(names) if n and len(n) <= 80]


def load(root: Path) -> dict:
    """``{"language": "ja", "names": {column: {"ja": …, "en": …}}}``."""
    path = root / FILE
    empty = {"language": "", "names": {}}
    try:
        if not path.resolve().is_relative_to(root.resolve()):
            return empty
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    if not isinstance(stored, dict) or not isinstance(stored.get("names"), dict):
        return empty
    names = {
        str(name): {k: str(v) for k, v in given.items() if k in (JA, EN)}
        for name, given in stored["names"].items()
        if isinstance(given, dict)
    }
    language = stored.get("language")
    return {"language": language if language in (JA, EN) else "", "names": names}


def store(root: Path, wish: Wish) -> dict:
    """Keep *wish* for the project; what is kept now."""
    from apps.infra.hub_api._files import write_atomically

    kept, path = load(root), root / FILE
    for name, to in wish.names.items():
        if writes_japanese(to):
            # The word for an English paper comes from it, when there is one.
            both = {JA: to, EN: translated(to)}
        else:
            both = {EN: to}
        kept["names"][name] = {k: v for k, v in both.items() if v}
    kept["language"] = wish.language or kept["language"]
    if path.is_symlink() or not path.parent.resolve().is_relative_to(root.resolve()):
        raise paper.CannotWrite("link")
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(kept, ensure_ascii=False, indent=2) + "\n"
    write_atomically(path, text.encode("utf-8"))
    return kept


def shown(kept: dict, name: str, language: str) -> str:
    """The person's name for *name* in *language*; "" when he gave none."""
    given = kept["names"].get(name) or {}
    if language == JA:
        return given.get(JA) or given.get(EN) or ""
    return given.get(EN) or ""


def with_shown(kept: dict, result: dict, language: str) -> dict:
    """*result* with his names, for an answer in the chat."""
    value = result.get("value") or ""
    return {
        **result,
        "value": shown(kept, value, language) or value,
        "groups": [
            {**g, "name": shown(kept, g["name"], language) or g["name"]}
            for g in result["groups"]
        ],
    }


def language_of(root: Path, message: str, kept: dict | None = None) -> str:
    """The language of the paragraph and the figure.

    What he asks for now, else what he asked for before. Else Japanese for a
    person who writes Japanese, as long as the paper holds no English text. Never
    Japanese where the Writer would leave its letters out of the PDF.
    """
    if not paper.can_be_japanese():
        return EN
    asked = language_in(message) or (kept or load(root))["language"]
    if asked:
        return asked
    if writes_japanese(message) and not paper.has_english_text(root):
        return JA
    return EN


# EOF
