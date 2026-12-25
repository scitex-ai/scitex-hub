"""Which numbers of a reply stand in nothing the model was given.

Operator, 2026-12-23 (uid 3683): an AI should show the grounds of what it says,
and the two should be checked against each other. Dev, the same day: asked to
change a figure, the model answered 「現在の文（10月1万4,008台）」 while the article
said 1万3,790台; the number came from its own earlier wrong answer.

A number has a source when it stands (perhaps rounded, or with another scale)
in the text the model was given, in a message of the person, or in a result of
this turn. The model's own earlier answers are no source. A number calculated
from two others of the reply has one too. What is left is reported as "no
source found", never as wrong.

Checked are turns about data (the page gave its state, or a tool returned
values), and replies that present their numbers as read from a source although
nothing was read (data_claims.py; dev, 2026-12-23: 13 invented monthly values).
General knowledge ("water boils at 100 °C") is not the subject.
"""

from __future__ import annotations

import re
from decimal import Decimal, DivisionByZero, InvalidOperation

from scitex_sdk.numbers_in_text import Number, find_numbers, same_value

from .data_claims import claims_reading, is_data, shows_data, typed_values
from .reply_check import without_step_lines

#: The step-log name of a reply with numbers that stand nowhere.
UNSOURCED_NUMBERS = "unsourced_numbers"
#: The step-log name of a reply whose values look read from a source, when
#: nothing was read and most of them stand nowhere. It is not shown.
INVENTED_DATA = "invented_data"

#: How an app's system text gives the present state of what the page shows: a
#: heading ``=== …今の状態… ===``, and the text up to the next such heading.
_STATE = re.compile(r"^=== [^\n]*今の状態[^\n]*===\n(.*?)(?=^=== |\Z)", re.S | re.M)
#: "The article says ...": the next number must stand in the article itself,
#: not in some other table (「現在の文（10月1万4,008台）」).
_STATES_ARTICLE = re.compile(
    r"(?:現在の|今の|いまの|元の)(?:文|記事|本文)|記事に(?:は|ある)|記事では"
    r"|\bthe article (?:says|states|has)\b|\bcurrent (?:sentence|text)\b",
    re.IGNORECASE,
)
#: Text whose numbers claim nothing: code, addresses.
_NOT_PROSE = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`|https?://[^\s)）」]+", re.DOTALL)
#: At most so many numbers of a reply are tried as the parts of a calculation.
_MAX_PARTS = 30
#: A table's cell may be in these units (scitex_sdk.numbers_in_text).
_SCALES = {Decimal(10) ** power for power in (0, 3, 4, 6, 8)}
#: A tool that returned more values than this did read data.
_MAX_RETURNED = 100


def page_state(messages: list[dict]) -> str:
    """The present state of the page's article, as an app's system text gave it."""
    return "\n".join(
        found
        for message in messages
        if message.get("role") == "system"
        for found in _STATE.findall(str(message.get("content") or ""))
    )


def _text(content) -> str:
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text") or "") for part in content if isinstance(part, dict)
        )
    return str(content or "")


def _values(text: str) -> set[Number]:
    """The numbers of *text*, each once, without their places."""
    return _once(find_numbers(text))


def _once(numbers) -> set[Number]:
    """*numbers*, each once, without their places."""
    return {Number(n.value, n.unit, n.sign, n.step, n.kind, 0, 0) for n in numbers}


def _claims(number: Number) -> bool:
    """Whether the number states a value a reader could rely on."""
    if number.kind != "value":
        return False
    if number.unit or number.step != 1:
        return True
    # A bare whole number: a short one counts something, 2026 is a year.
    return abs(number.value) >= 100 and not 1900 <= abs(number.value) <= 2100


def _calculated(number: Number, parts: list[Number]) -> bool:
    """Whether *number* is the difference, sum, ratio or change of two *parts*."""
    wanted = abs(number.value)
    for i, a in enumerate(parts):
        for b in parts[i + 1 :]:
            if a.unit != b.unit:
                continue
            x, y = abs(a.value), abs(b.value)
            results = [abs(x - y), x + y]
            try:
                for top, bottom in ((x, y), (y, x)):
                    ratio = top / bottom
                    results += [ratio, ratio * 100, abs(ratio - 1) * 100]
            except (DivisionByZero, InvalidOperation):
                pass
            if any(abs(wanted - r) <= number.step for r in results):
                return True
    return False


def _backs(source: Number, number: Number) -> bool:
    """Whether *source* is as exact as *number*: a "1" somewhere in the
    instructions is no source of 1.20."""
    if not same_value(number, source):
        return False
    if source.step <= number.step or not number.value:
        return True
    # The same amount in full: 1.10 of 1.1, or a cell in millions, 38,300, of
    # 383億円 (same_value has found the scale; here nothing may be left over).
    ratio = abs(source.value / number.value)
    return ratio in _SCALES


class NumberSources:
    """What one turn was given, and which numbers of its reply are not in it."""

    def __init__(self, messages: list[dict]):
        given = "\n".join(
            _text(m.get("content")) for m in messages if m.get("role") != "assistant"
        )
        asked = "\n".join(
            _text(m.get("content")) for m in messages if m.get("role") == "user"
        )
        self.given = _values(given)
        #: What the article itself says ("" = the page gave none), and the person.
        self.state = _values(page_state(messages))
        self.asked = _values(asked)
        self.about_data = any(n.kind == "value" for n in self.state)
        questions = [_text(m.get("content")) for m in messages if m.get("role") == "user"]
        self.question = questions[-1] if questions else ""
        #: What the model's earlier answers said: no source, but not made up now.
        self.answered = _values(
            "\n".join(
                _text(m.get("content")) for m in messages if m.get("role") == "assistant"
            )
        )
        #: Whether a tool of this turn returned values.
        self.read = False
        #: Whether the person attached an image: the model may read values off it
        #: that nothing here can see.
        self.has_image = any(
            isinstance(part, dict) and part.get("type") == "image_url"
            for m in messages
            if isinstance(m.get("content"), list)
            for part in m["content"]
        )
        #: The values the tools of this turn returned.
        self.returned: set[Number] = set()

    def add(self, data: str, *, changes: bool, read: bool = True) -> None:
        """A result of this turn; *changes*: the step may have changed the article;
        *read*: it succeeded and may hold data."""
        found = _values(data)
        self.read = self.read or (read and any(_claims(n) for n in found))
        self.returned |= {n for n in found if n.kind == "value"}
        self.given |= found
        if changes:
            self.asked |= found
        self.about_data = self.about_data or any(n.kind == "value" for n in found)

    def missing(self, text: str) -> list[str]:
        """The numbers of the reply *text* that have no source, as written."""
        if self.has_image:
            return []
        text, numbers = self._numbers(text)
        unread = self._as_if_read(text, numbers)
        if unread:
            unknown = self._unknown_of_unread(text, numbers)
            return list(dict.fromkeys(text[n.start : n.end].strip() for n in unknown))
        if not self.about_data:
            return []
        if self._none_returned(text, numbers):
            data = [n for n in numbers if is_data(n)]
            return list(dict.fromkeys(text[n.start : n.end].strip() for n in data))
        of_article = self._of_article(text, numbers) if self.state else set()
        known, unknown = [], []
        for number in numbers:
            place = self.state | self.asked if number in of_article else self.given
            found = any(_backs(source, number) for source in place)
            (known if found else unknown).append(number)
        parts = known[:_MAX_PARTS]
        return list(
            dict.fromkeys(
                text[n.start : n.end].strip()
                for n in unknown
                if n in of_article or not _calculated(n, parts)
            )
        )

    def invented(self, text: str) -> bool:
        """Whether most values of the reply *text* look read and stand nowhere.

        Not so when only some lack a source, when the person typed numbers that
        may have been worked on, or when an earlier answer gave them: those
        are named (:meth:`missing`), and the reply stays.
        """
        if self.has_image:
            return False
        text, numbers = self._numbers(text)
        if self._none_returned(text, numbers):
            return True
        if typed_values(self.question) or not self._as_if_read(text, numbers):
            return False
        data = [n for n in numbers if is_data(n)]
        new = [
            n
            for n in self._unknown_of_unread(text, numbers)
            if not any(_backs(source, n) for source in self.answered)
        ]
        return bool(new) and len(new) * 2 >= len(data)

    @staticmethod
    def _numbers(text: str) -> tuple[str, list[Number]]:
        """The words of a reply, and the numbers in them that state a value."""
        text = without_step_lines(text)
        text = _NOT_PROSE.sub(lambda m: " " * len(m[0]), text)
        return text, [n for n in find_numbers(text) if _claims(n)]

    def _as_if_read(self, text: str, numbers: list[Number]) -> bool:
        """Whether nothing was read and the reply presents values as if it was."""
        data = [n for n in numbers if is_data(n)]
        if self.read or not data:
            return False
        return claims_reading(text, self.question) or shows_data(
            text, data, self.question
        )

    def _none_returned(self, text: str, numbers: list[Number]) -> bool:
        """Whether tools answered, and yet not one of the reply's dated values
        stands anywhere or follows from what they returned: an extraction that
        says only "13 rows saved, 5.5 MB", and a table of invented values.
        """
        # A 0 stands in many results (no errors) and says nothing.
        data = [n for n in numbers if is_data(n) and n.value]
        if not self.read or len(self.returned) > _MAX_RETURNED:
            return False
        if not shows_data(text, data, self.question, dated_only=True):
            return False
        sources = self.given | self.answered
        if any(_backs(source, n) for n in data for source in sources):
            return False
        # Changes by month, worked out from levels the reply does not repeat.
        parts = [n for n in self.returned | self.state if n.value]
        return not any(_calculated(n, parts) for n in _once(data))

    def _unknown_of_unread(self, text: str, numbers: list[Number]) -> list[Number]:
        """The values without a source, in a reply that looks read and is not."""
        of_article = self._of_article(text, numbers) if self.state else set()
        given = self.given
        if not self.about_data and not claims_reading(text, self.question):
            given = given | self.answered  # a table shown again, in other words
        known, unknown = [], []
        for number in numbers:
            place = self.state | self.asked if number in of_article else given
            found = any(_backs(source, number) for source in place)
            if found:
                known.append(number)
            elif number in of_article or is_data(number):
                unknown.append(number)
        parts = known[:_MAX_PARTS]
        return [n for n in unknown if n in of_article or not _calculated(n, parts)]

    @staticmethod
    def _of_article(text: str, numbers: list[Number]) -> set[Number]:
        """The first number after each "the article says", in the same sentence."""
        found = set()
        for words in _STATES_ARTICLE.finditer(text):
            after = [n for n in numbers if n.start >= words.end()]
            if after and not re.search(r"[。\n]", text[words.end() : after[0].start]):
                found.add(after[0])
        return found


# EOF
