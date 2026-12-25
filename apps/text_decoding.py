"""A file's bytes as text, in the encoding they are written in.

The same rule as ``static/shared/ts/utils/decode-text.ts``. Much Japanese
public data is cp932 (Shift_JIS); read as UTF-8 it loses all Japanese. Every
try is strict. EUC-JP comes before cp932, because cp932 accepts most EUC-JP
text as half-width katakana. The result must look like Japanese, because a few
accented letters (Latin-1) can also pass. Kanji without any kana that cp932
reads as half-width katakana may be either: not guessed.

For showing and reading only. Never write a file back from text whose
encoding is not UTF-8.
"""

import re

_KANA = re.compile("[\\u3041-\\u30fa]")
_JAPANESE = re.compile(
    "[\\u3041-\\u30fa]|[\\u3000-\\u30ff\\u4e00-\\u9fff\\uff01-\\uff60]{2}"
)
_HALF_WIDTH_ONLY = re.compile("[\\x00-\\x7f\\uff61-\\uff9f]*")


def _strictly(data: bytes, encoding: str) -> str | None:
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        return None


def japanese_text(data: bytes) -> tuple[str, str] | None:
    """``(text, encoding)`` of Japanese text that is not UTF-8, if it is that."""
    euc_jp, cp932 = _strictly(data, "euc-jp"), _strictly(data, "cp932")
    if (
        euc_jp is not None
        and cp932 is not None
        and not _KANA.search(euc_jp)
        and _HALF_WIDTH_ONLY.fullmatch(cp932)
    ):
        return None
    for text, encoding in ((euc_jp, "euc-jp"), (cp932, "cp932")):
        if text is not None and _JAPANESE.search(text):
            return text, encoding
    return None


def decode_text(data: bytes) -> tuple[str, str | None]:
    """The text and its encoding; ``None``: unknown, unreadable characters replaced."""
    text = _strictly(data, "utf-8-sig")
    if text is not None:
        return text, "utf-8"
    return japanese_text(data) or (data.decode("utf-8", errors="replace"), None)


# EOF
