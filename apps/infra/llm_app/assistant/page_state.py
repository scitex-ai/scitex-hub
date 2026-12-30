"""What the page shows now, told to the model right before the person's message.

An app's system text may hold the present state of the page's document, under a
heading ``=== ...今の状態... ===``. At the head of a long conversation it lost
against the model's own earlier wrong answers (dev, 2026-12-23: asked twice, the
model repeated 「現在の文（10月1万4,008台）」 while the state said 1万3,790台).
So it is taken out of the system text and stands after the conversation.

That was not enough in a long conversation: asked the same question again, the
model copied its old answer to it, word for word, with the right state one
message further down. A page that tells its present state therefore also
shortens the conversation (:func:`without_old_answers`): what the person wrote
stays, the model's older answers become one line with the operations that ran.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections import Counter

logger = logging.getLogger(__name__)

#: The heading, and the text up to the next heading of the same form.
STATE = re.compile(r"^=== [^\n]*今の状態[^\n]*===\n(.*?)(?=^=== |\Z)", re.S | re.M)

#: The model's newest answers, kept as they are: "make that shorter" means them.
RECENT_ANSWERS = 2
#: A step that ran, as the pane writes it into an answer (「記事を直す · done 4.4 s」).
_RAN = re.compile(r"^(.*\S)[ \t]*·[ \t]*done(?:[ \t]+\d+(?:\.\d+)?[ \t]*s\b.*|[ \t]*)$", re.M)

_NOTE = (
    "This is the state now, read from the files for this message. Where an earlier "
    "answer in this conversation says something else, that answer was wrong or is "
    "out of date: use this, and do not repeat the earlier answer.\n"
    "これは、このメッセージのために、いまファイルから読んだ状態です。会話の中の以前の"
    "説明と違うときは、こちらが正しいです。"
)


def split_state(system_text: str) -> tuple[str, list[dict]]:
    """``(the system text without the state, the state as a message)``.

    The list is empty when the text holds no state, and the text is unchanged.
    """
    found = [match.group().strip() for match in STATE.finditer(system_text)]
    if not found:
        return system_text, []
    rest = re.sub(r"\n{3,}", "\n\n", STATE.sub("", system_text)).strip()
    content = "\n\n".join([*found, _NOTE])
    logger.info("page state before the message: %d characters", len(content))
    return rest, [{"role": "system", "content": content}]


def _wording(text: str) -> str:
    """*text* for comparison: without width, case, spaces and end marks."""
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return re.sub(r"[\s。、.,!?]+", "", text)


def _left_out(text: str) -> str:
    """One line in place of an older answer: which operations ran in it."""
    ran = Counter(name.strip() for name in _RAN.findall(text))
    steps = "、".join(
        f"{name}（{count} 回）" if count > 1 else name for name, count in ran.items()
    )
    told = f"実行した操作：{steps}" if steps else "実行した操作はありません"
    # 「さっきの案の2番目で」, when that answer is left out, must not end in a guess.
    return (
        f"（以前の回答は省略しました。{told}。今の内容は、最後の「今の状態」にあります。"
        "省略した回答の中身を聞かれたら、推測せず、どの内容かを聞き返します）"
    )


def without_old_answers(history, question: str):
    """The browser's conversation with the model's older answers left out.

    Left out are all but the newest :data:`RECENT_ANSWERS`, and every earlier
    answer to a question worded like *question*. The person's words all stay.
    """
    if not isinstance(history, list):
        return history
    answers = [
        place
        for place, item in enumerate(history)
        if isinstance(item, dict) and item.get("role") == "assistant"
    ]
    keep = set(answers[-RECENT_ANSWERS:])
    asked, now = "", _wording(question)
    kept, shortened = [], 0
    for place, item in enumerate(history):
        if isinstance(item, dict) and item.get("role") == "user":
            asked = _wording(item.get("text"))
        elif place in answers and (place not in keep or (now and asked == now)):
            item = {**item, "text": _left_out(str(item.get("text") or ""))}
            shortened += 1
        kept.append(item)
    if shortened:
        logger.info("older answers left out of the conversation: %d", shortened)
    return kept


# EOF
