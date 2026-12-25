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


#: The step-log name of a reply that says something was edited, with no tool
#: called. It may be true: a sentence pasted into the chat needs no tool.
NO_TOOL_EDIT = "no_tool_edit"

#: The same when tools were called, but none that changes something succeeded:
#: they only read, or the edit failed.
NO_CHANGE_MADE = "no_change_made"

#: The model ended its turn without a word (dev, 2026-12-23): the pane showed
#: nothing at all, and the turn could not be saved.
EMPTY_REPLY = "empty_reply"

#: A step as the pane shows it ("記事を直す · done 4.4 s", tool-tags.ts). Only the
#: pane writes one; in a reply it is copied from the history. The words are those
#: of ``project_app.templatetags.page_words.STEP_ENDS``, in English and Japanese.
_STEP_LINE = re.compile(
    r"^.*·[ \t]*(?:done|failed|timed out|not run \(limit\)|skipped|running"
    r"|waiting for your confirmation"
    r"|完了|失敗|時間切れ|未実行（上限）|省略|実行中|確認待ち)(?:[ \t]+\d+(?:\.\d+)?[ \t]*s\b.*|[ \t]*)$",
    re.MULTILINE,
)
#: "I edited it" in Japanese (dev, 2026-12-23: 「短くして直しました（新しい版は
#: v4…）」, no tool called, no v4). Not a question (…ましたか).
_EDIT_CLAIM = re.compile(
    r"(?:直し|外し|並べ替え|並び替え|入れ替え|差し替え|置き換え|書き換え|書き加え"
    r"|追加し|修正し|短くし|長くし|移し|移動し|変え|変更し|消し|削除し|加え|反映し"
    r"|登録し|設定し|取り込み|仕上げ|整え|挿入し|適用し|更新し|保存し)"
    r"(?:て(?:おき|い|あり)?)?ました(?!か)"
    # 「並べ替えができました」「修正は完了しています」「差し替え済みです」
    r"|(?:並べ替え|並び替え|入れ替え|差し替え|置き換え|書き換え|書き直し|手直し|修正"
    r"|編集|変更|削除|追加|移動|更新|作成|保存|反映|登録|設定|挿入|適用|取り込み)"
    r"(?:作業)?[がはをも]?(?:でき|終え|終わり|完了し|完成し|済ませ|済み|行い|いたし|致し)"
    r"(?:ました|です|ています|てあります)(?!か)"
)
#: "I wrote it": usually the reply itself holds what was written, so it counts
#: only in a short reply.
_WRITE_CLAIM = re.compile(r"(?:作り|まとめ|書き|描き|生成し)ました(?!か)")
_SHORT_REPLY = 200
#: A saved version, which only a tool can make.
_NEW_VERSION = re.compile(r"新しい版|(?<![A-Za-z0-9])v\d+|\bnew version\b", re.IGNORECASE)


#: A version said to be the new one, with its number. Checked by itself: a list
#: of verbs always misses one (dev, 2026-12-23: 「並べ替えができました（新しい版は
#: v15…）」 reached the reader; the newest was v14).
_NAMED_VERSION = re.compile(
    # Not 「新しい版（v15）はできていません」: that is honest.
    r"(?:新しい|最新の)(?:版|バージョン)[^。\n]{0,10}?(?<![A-Za-z0-9])v[ ]?(\d+)(?!\d)"
    r"(?![^。\n]{0,14}(?:ません|ない|なかった))"
    r"|(?<![A-Za-z0-9])v[ ]?(\d+)[ ]?(?:に|へ|として)[^。\n]{0,8}?ました(?!か)"
    r"|\bnew version\b[^.\n]{0,12}?\bv[ ]?(\d+)",
    re.IGNORECASE,
)
#: The step-log name of a reply that names a version no step of it returned.
UNKNOWN_VERSION = "unknown_version"


def new_versions(text: str) -> set[int]:
    """The numbers of the versions *text* calls new."""
    return {
        int(number)
        for match in _NAMED_VERSION.finditer(text or "")
        for number in match.groups()
        if number
    }


def versions_in(text: str) -> set[int]:
    """The version numbers written in a text the model was given (``v14``)."""
    return {int(n) for n in re.findall(r"(?<![A-Za-z0-9])v[ ]?(\d{1,6})\b", text or "")}


def without_step_lines(text: str) -> str:
    """*text* without the pane's step lines (older saved answers carry some)."""
    return _STEP_LINE.sub("", text or "").strip()


def claims_edit(text: str) -> bool:
    """Whether ``text`` says something was edited or written, truly or not."""
    text = text or ""
    return bool(
        _EDIT_CLAIM.search(text)
        or (
            _WRITE_CLAIM.search(text)
            and (len(text) <= _SHORT_REPLY or _NEW_VERSION.search(text))
        )
    )


def claims_done(text: str) -> bool:
    """Whether ``text`` says an action was carried out (:data:`COMPLETION_CLAIMS`),
    shows a step of its own, or an edit together with a saved version."""
    text = text or ""
    if _STEP_LINE.search(text) or (claims_edit(text) and _NEW_VERSION.search(text)):
        return True
    if any(claim in text for claim in COMPLETION_CLAIMS["ja"]):
        return True
    return bool(_EN_CLAIM_SHAPES.search(text))


#: The step-log name of a reply to a Japanese question that holds characters
#: Japanese does not use (Chinese or Korean ones).
FOREIGN_IN_REPLY = "foreign_in_reply"

_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
_KANJI_OR_HANGUL = re.compile(
    r"[\u4e00-\u9fff\uac00-\ud7a3\u1100-\u11ff\u3130-\u318f]"
)


def _encodes(character: str, codec: str) -> bool:
    try:
        character.encode(codec)
    except UnicodeEncodeError:
        return False
    return True


def not_japanese(text: str) -> list[str]:
    """The Chinese and Korean characters of *text* that Japanese does not use.

    Hangul (dev, 2026-12-22: 「…探し始める까요？」), or a kanji of the Chinese standard set (GB 2312) that the Japanese one (code
    page 932) lacks, such as 这 or 样; in order, each once. Traditional Chinese
    and words made of characters both languages have (填入) are not found.
    Checked by the SERI team on 2026-12-22: 7 hits in 26,575 kanji of saved
    chats, all of them Chinese; name characters such as 髙 and 﨑 are not hits.
    """
    return [
        c
        for c in dict.fromkeys(_KANJI_OR_HANGUL.findall(text or ""))
        if not _encodes(c, "cp932")
        and (not "\u4e00" <= c <= "\u9fff" or _encodes(c, "gb2312"))
    ]


def is_japanese(text: str) -> bool:
    """Whether *text* is written in Japanese: it has kana."""
    return bool(_KANA.search(text or ""))


def no_tool_called_line(language: str | None) -> str:
    """Shown instead of a reply that claims an action no tool ran this turn."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        return _(
            "No operation was run in this reply (no tool was called). "
            "Ask again to run it."
        )


def nothing_changed_line(language: str | None) -> str:
    """Shown over a reply that says it edited something when no step did."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        return _("Nothing was changed in this reply.")


def unknown_version_line(language: str | None) -> str:
    """Shown over a reply that names a version its steps did not return."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        return _("The version named here is not in the results of this reply.")


def invented_data_line(language: str | None, *, can_read: bool = True) -> str:
    """Shown instead of a reply whose values were read nowhere (number_check.py);
    *can_read*: the turn had tools, so asking to read the source can help."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        said = _("The numbers in this reply were not read from the material.")
        if can_read:
            todo = _(
                "So they are not shown. Name the material and ask again to read it."
            )
        else:
            todo = _(
                "So they are not shown. The AI cannot open materials in this "
                "conversation now: paste the values into your message."
            )
    return f"{said}\n\n{todo}"


def empty_reply_line(language: str | None, *, changed: bool) -> str:
    """Shown when the model wrote no reply; *changed*: a step may have changed something."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        if changed:
            return _("The AI wrote no reply. The steps shown here were run.")
        return _("The AI wrote no reply, and nothing was changed. Please ask again.")


# EOF
