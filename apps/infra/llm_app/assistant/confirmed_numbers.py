"""A reply that "confirms" a number nobody looked at.

Dev, 2026-12-24: a person had typed 589.1 and asked where it comes from. The model
answered 「対象列の数値の平均が589.1であることが確認できます」. No step had read
anything, and the mean of that column was 554.0. The number has a source (the
person's own message, number_check.py), so only the word "confirmed" is wrong.
"""

from __future__ import annotations

import re

#: The step-log name of such a reply.
UNCHECKED_NUMBER = "unchecked_number"

_CONFIRMS = re.compile(
    r"確認(?:でき|し(?:ました|た|て(?:い|お)|済み)|済み)|確かめ(?:ました|られ)|検証し"
    r"|(?:計算|算出|集計)(?:し(?:ました|た(?!い)|て(?:い|お))|され|の結果)"
    r"|正しいこと(?:が|を)"
    r"|\b(?:confirmed|verified|checked|calculated|computed)\b",
    re.IGNORECASE,
)
#: 「確認できませんでした」, "not verified": said honestly.
_NOT = re.compile(
    r"ません|ない|なかった|できず|ください|しましょう|ますか"
    r"|\b(?:not|cannot|can't|could|should|please|if)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_SENTENCE = re.compile(r"[^。！？!?\n]+")


def confirms_a_number(text: str, question: str) -> bool:
    """Whether a sentence of *text* says that a number of the person's *question*
    was checked or calculated."""
    asked = set(_NUMBER.findall(question or ""))
    return any(
        asked.intersection(_NUMBER.findall(sentence))
        and _CONFIRMS.search(sentence)
        and not _NOT.search(sentence)
        for sentence in _SENTENCE.findall(text or "")
    )


def unchecked_line(language: str | None) -> str:
    """Shown in place of the reply."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        return _(
            "I have not checked this number: no step of this reply read or "
            "calculated anything. Shall I calculate it from your table?"
        )


# EOF
