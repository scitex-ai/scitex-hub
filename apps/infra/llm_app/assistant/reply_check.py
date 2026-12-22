"""The server's check of a reply on a turn that offered tools and called none.

Dev run 2026-12-22: asked 「アンケートを集計して」, a model called no tool (1.6 s)
and answered 「集計が完了しました…有効回答は5件」, copied from an earlier answer
in the history. Such a reply is not shown as done: the finish gate
(finish_gate.py) first asks the SAME model again, and after its cap turn.py
replaces the reply with :func:`no_tool_called_line` and logs a ``check`` step
(:data:`NO_TOOL_CLAIM`). It never asks another model.
"""

from __future__ import annotations

import re

#: The step-log name (``AssistantStep.KIND_CHECK``) of a reply that claimed a
#: done action on a turn that offered tools and called none.
NO_TOOL_CLAIM = "no_tool_claim"


#: Wording by which a reply says an action was carried out. On a turn that
#: offered tools and called none, such a reply is not shown as done (dev run
#: 2026-12-22: 「集計が完了しました…有効回答は5件」 copied from the history, no
#: tool called). Japanese past-polite forms are claims wherever they stand.
#: English words count only in a claim's shape (``I've created``, ``has been
#: saved``, ``successfully deleted``, a bare ``Done.``), so a plain answer such
#: as "the project was created in May" is left alone.
COMPLETION_CLAIMS = {
    "ja": (
        "完了しました",
        "実行しました",
        "作成しました",
        "削除しました",
        "集計しました",
        "保存しました",
        "更新しました",
        "公開しました",
        "送信しました",
        "変更しました",
        "完了です",
    ),
    "en": (
        "done",
        "completed",
        "created",
        "deleted",
        "saved",
        "finished",
        "published",
        "submitted",
        "updated",
        "tallied",
    ),
}
_EN_CLAIM = "|".join(COMPLETION_CLAIMS["en"])
_EN_CLAIM_SHAPES = re.compile(
    rf"\b(?:(?:i|we)(?:'ve| have)?|(?:has|have) been|(?:is|are) now|successfully)"
    rf"\s+(?:(?:just|now|already|successfully|all)\s+)*(?:{_EN_CLAIM})\b"
    rf"|^\s*(?:all\s+)?(?:{_EN_CLAIM})\s*[.!]",
    re.IGNORECASE | re.MULTILINE,
)


def claims_done(text: str) -> bool:
    """Whether ``text`` says an action was carried out (:data:`COMPLETION_CLAIMS`)."""
    text = text or ""
    if any(claim in text for claim in COMPLETION_CLAIMS["ja"]):
        return True
    return bool(_EN_CLAIM_SHAPES.search(text))


def no_tool_called_line(language: str | None) -> str:
    """Shown instead of a reply that claims an action no tool ran this turn."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        return _(
            "No operation was run in this reply (no tool was called). "
            "Ask again to run it."
        )


# EOF
