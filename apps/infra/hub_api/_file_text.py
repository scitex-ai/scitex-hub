"""The text of a small text file, as an answer of ``hub.files.get`` holds it.

An AI that calls the API through MCP does not follow addresses, so a signed
``download_url`` alone left it without the file. One reader for both callers:
``hub.files.get`` itself and the assistant pane
(``llm_app.assistant.file_contents``), which has its own, smaller limit.
"""

from __future__ import annotations

from pathlib import Path

#: What one answer of the API may hold as text, in bytes.
MAX_TEXT_BYTES = 64 * 1024


def text_of(target: Path, limit: int, otherwise: str) -> dict:
    """``{"content": text}``, or ``{"content_note": why there is none}``.

    A longer file is not cut but named, with *otherwise* as the way to read it.
    """
    size = target.stat().st_size
    if size > limit:
        return {
            "content_note": f"The file has {size} bytes; only files of up to "
            f"{limit} bytes are given as text. {otherwise}"
        }
    try:
        text = target.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        return {"content_note": "This is not a text file."}
    return {"content": text}


__all__ = ["MAX_TEXT_BYTES", "text_of"]


# EOF
