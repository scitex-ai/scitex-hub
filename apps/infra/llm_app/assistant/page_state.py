"""What the page shows now, told to the model right before the person's message.

An app's system text may hold the present state of the page's document, under a
heading ``=== ...今の状態... ===``. At the head of a long conversation it lost
against the model's own earlier wrong answers (dev, 2026-12-23: asked twice, the
model repeated 「現在の文（10月1万4,008台）」 while the state said 1万3,790台).
So it is taken out of the system text and stands after the conversation.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

#: The heading, and the text up to the next heading of the same form.
STATE = re.compile(r"^=== [^\n]*今の状態[^\n]*===\n(.*?)(?=^=== |\Z)", re.S | re.M)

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


# EOF
