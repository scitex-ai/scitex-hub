"""Title and authors of the paper, from one sentence of the person.

「タイトルを「睡眠不足と反応時間」にして。著者は渡辺花子（静岡大学）で」. The two files are
written as the Writer's own form writes them, so the form can read them after. An
authors file with commands of the person's own is left alone.

Only words of the message are used: an AI that offers a name or an institution the
person did not write is not followed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .results_paragraph import escaped

TITLE, AUTHORS = "00_shared/title.tex", "00_shared/authors.tex"
_SAMPLE_TITLE, _SAMPLE_AUTHOR = "Your Manuscript Title Here", "First Author"

_Q, _E = '[「『“"]', '[」』”"]'
_SO = r"(?:に(?:して|変え|直し|なおし)|で(?:お願い(?:します)?|す)?|です|だよ|でお願い)"
_TITLES = (
    re.compile(
        rf"(?:タイトル|題名|表題)[^「『“\"。\n]{{0,40}}{_Q}(?P<it>[^」』”\"\n]{{2,300}}){_E}"
    ),
    re.compile(
        rf"(?:タイトル|題名|表題)(?:は|を)\s*(?P<it>[^。\n?？]{{2,300}}?)\s*{_SO}?"
        r"(?=[。\n]|$|、\s*著者)"
    ),
    re.compile(
        r"\btitle\b\s*(?:is|to|should be|:)\s*[\"“]?(?P<it>[^\"”\n?]{2,300}?)[\"”]?"
        r"(?=[.;\n]|$|,? and (?:the )?authors?)",
        re.IGNORECASE,
    ),
)
_WRITERS = (
    re.compile(
        rf"著者(?:名)?(?:は|を|に|：|:)\s*(?P<it>[^。\n?？]{{1,500}}?)\s*{_SO}?(?=[。\n]|$)"
    ),
    re.compile(
        r"\bauthors?\b\s*(?:is|are|to|should be|:)\s*(?P<it>[^\n;?]{2,500}?)(?=[.;]?\s*(?:\n|$))",
        re.IGNORECASE,
    ),
)
_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.ASCII)
#: 「タイトルを考えて」, 「著者は誰」: no title and no name.
_NO_TITLE = re.compile(
    r"(?:考え|つけ|付け|決め|変え|直し|なおし|教え|見せ|消し)て?$|たい$|^(?:まだ|何|どう)"
)
_NO_NAME = re.compile(
    r"誰|だれ|何|まだ|見本|サンプル|^(?:私|わたし|自分|僕|俺|me|I)$|[をはがて]"
)


@dataclass
class Author:
    name: str
    affiliation: str = ""


@dataclass
class Front:
    """What a message says about title and authors."""

    title: str = ""
    authors: list[Author] = field(default_factory=list)
    email: str = ""

    def __bool__(self) -> bool:
        return bool(self.title or self.authors)


# -------------------------------------------------------------- the message


def _split(names: str) -> list[str]:
    """At commas and 「と」 outside brackets."""
    parts, depth, part = [], 0, ""
    for char in re.sub(r"\s+and\s+", "、", names):
        depth += char in "（("
        depth -= char in "）)"
        if depth <= 0 and char in "、,，・と":
            parts.append(part)
            part = ""
        else:
            part += char
    return [p.strip(' 　「」『』"“”') for p in [*parts, part] if p.strip()]


def _author(text: str) -> Author | None:
    found = re.fullmatch(
        r"(?P<name>[^（()）]+?)\s*(?:[（(](?P<place>[^（()）]+)[）)])?", text
    )
    if not found:
        return None
    name = " ".join(found["name"].split())
    if not 2 <= len(name) <= 80 or _NO_NAME.search(name) or re.search(r"\d", name):
        return None
    return Author(name, " ".join((found["place"] or "").split()))


def read(message: str) -> Front:
    """Title and authors that *message* states; nothing half understood."""
    text = message or ""
    front = Front()
    for form in _TITLES:
        found = form.search(text)
        said = " ".join(found["it"].split()) if found else ""
        if said and not _NO_TITLE.search(said):
            front.title = said
            break
    mail = _MAIL.search(text)
    for form in _WRITERS:
        found = form.search(_MAIL.sub("", text))
        names = _split(found["it"]) if found else []
        names = [n for n in names if not re.search(r"連絡先|メール|e-?mail", n, re.I)]
        people = [_author(p) for p in names]
        if people and all(people):
            front.authors = people
            front.email = mail[0] if mail else ""
            break
    return front


def of_ai(arguments: dict, message: str) -> Front:
    """What an AI read, as far as the person wrote it."""
    flat = " ".join((message or "").split())

    def his(value) -> str:
        said = " ".join(str(value or "").split())
        return said if said and said in flat else ""

    front = Front(title=his(arguments.get("title")), email=his(arguments.get("email")))
    given = arguments.get("authors")
    for item in given if isinstance(given, list) else []:
        if isinstance(item, dict) and (name := his(item.get("name"))):
            front.authors.append(Author(name, his(item.get("affiliation"))))
    return front


# --------------------------------------------------------------- the files


def _closing(text: str, start: int) -> int:
    """Behind the brace that closes the one at *start*; -1 when none does."""
    depth, i = 0, start
    while i < len(text):
        if text[i] == "\\":
            i += 1
        elif text[i] == "%":
            i = text.find("\n", i)
            if i < 0:
                return -1
        elif text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def with_title(text: str, title: str) -> str | None:
    """title.tex with *title*; None when the file has another form."""
    for command in ("\\newcommand{\\scitexmanuscripttitle}", "\\title"):
        at = text.find(command + "{")
        if at < 0:
            continue
        start = at + len(command)
        end = _closing(text, start)
        if end > 0:
            return f"{text[:start]}{{%\n{escaped(title)}\n}}{text[end:]}"
    return None


_COMMAND = re.compile(r"\\(author|address|cortext)(?:\[[^\]]*\])?\s*(?=\{)")


def with_authors(text: str, authors: list[Author], email: str) -> str | None:
    """authors.tex with *authors*; None when it has commands of the person's own."""
    first = last = None
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
        elif text[i] == "%":
            end = text.find("\n", i)
            i = len(text) if end < 0 else end + 1
        else:
            found = _COMMAND.match(text, i)
            end = _closing(text, found.end()) if found else -1
            if end < 0:
                return None
            first, last, i = i if first is None else first, end, end
    if first is None:
        return None
    places = list(dict.fromkeys(a.affiliation for a in authors if a.affiliation))
    lines = []
    for number, author in enumerate(authors):
        option = (
            f"[{places.index(author.affiliation) + 1}]" if author.affiliation else ""
        )
        mark = "\\corref{cor1}" if email and number == 0 else ""
        lines.append(f"\\author{option}{{{escaped(author.name)}{mark}}}")
    if places:
        lines.append("")
        lines += [f"\\address[{n}]{{{escaped(p)}}}" for n, p in enumerate(places, 1)]
    if email:
        note = f"Corresponding author. Email: {escaped(email)}"
        lines += ["", f"\\cortext[cor1]{{{note}}}"]
    return text[:first] + "\n".join(lines) + text[last:]


def still_sample(workspace: Path) -> list[str]:
    """Which of title and authors nobody has filled in."""
    left = []
    for name, file, sample in (
        ("title", TITLE, _SAMPLE_TITLE),
        ("authors", AUTHORS, _SAMPLE_AUTHOR),
    ):
        try:
            if sample in (workspace / file).read_text(encoding="utf-8"):
                left.append(name)
        except (OSError, UnicodeDecodeError):
            continue
    return left


# EOF
