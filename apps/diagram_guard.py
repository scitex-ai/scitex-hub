"""Diagram files that carry program code are not handed to the diagram viewers.

The viewers of ``.mmd``/``.mermaid``/``.dot``/``.gv`` files draw what the file
says. A file of another person's project must not be able to run anything in
the reader's session, whatever the viewer does with it, also one that a browser
still has cached. So the views that serve a file's content for the viewers are
wrapped with :func:`withhold_active_diagrams`: a diagram with markup or links
that can run code is answered without content (the viewer says the file is
empty); every other diagram, and every other file, passes unchanged. A
download is not touched.

Tables (``.csv``, ``.tsv``) are judged the same way by :func:`table_runs_code`:
their viewer puts the cells into the page. ``<0.001`` or ``a < b`` is no markup.
"""

import functools
import html
import json
import logging
import re

from django.http import JsonResponse

logger = logging.getLogger(__name__)

DIAGRAM_SUFFIXES = (".mmd", ".mermaid", ".dot", ".gv")
TABLE_SUFFIXES = (".csv", ".tsv")
#: Largest file looked at; a larger one is withheld.
MAX_DIAGRAM_BYTES = 2_000_000
MAX_TABLE_BYTES = 200_000_000

#: Elements that load or run something, with or without attributes.
_ELEMENT = re.compile(
    r"<\s*/?\s*(script|iframe|frame|frameset|object|embed|applet|svg|math|link|meta|"
    r"base|form|style|img|image|video|audio|source|input|button|textarea|select|"
    r"details|template|marquee|body|html|animate\w*|set|portal|a)\b",
    re.I,
)
#: An event handler on any element: looked for after the first opening tag, in
#: two linear searches (one lazy pattern would take minutes on a hostile file).
_OPENING = re.compile(r"<\s*[a-z]", re.I)
_HANDLER = re.compile(r"[\s/\"'`>]on[a-z]{3,}\s*=", re.I)
#: A link that is code, however it is spaced.
_CODE_LINK = re.compile(
    r"(javascript|vbscript|livescript):|data:(text/html|image/svg)", re.I
)
#: A Mermaid click that calls a function of the page instead of opening a link.
_CALL = re.compile(
    r"\bcall\s+[\w.$]+\s*\(|\bcallback\s+\S+\s+[\"']|"
    r"(?:^|[;\n])\s*click\s+\S+\s+(?!href\b|[\"'])\S",
    re.I,
)
#: In a table cell a tag starts right after "<"; nothing is decoded before.
_TABLE_ELEMENT = re.compile(_ELEMENT.pattern.replace(r"<\s*/?\s*(", "<("), re.I)
_TABLE_OPENING = re.compile(r"<[a-z]", re.I)
#: Dropped before a link is judged; also a written-out \n, \r, \t.
_INVISIBLE = re.compile(
    r"(?:[\s\x00-\x20\x7f-\xa0\u200b-\u200f\u2028\u2029\ufeff]|\\[nrt])+"
)


def _has_handler(text: str) -> bool:
    opening = _OPENING.search(text)
    return opening is not None and _HANDLER.search(text, opening.end()) is not None


def runs_code(text: str) -> bool:
    """True when a diagram's text could run code in the page that draws it."""
    for _ in range(3):  # &amp;lt; and friends: as often as a viewer may decode
        if _ELEMENT.search(text) or _has_handler(text) or _CALL.search(text):
            return True
        if _CODE_LINK.search(_INVISIBLE.sub("", text)):
            return True
        decoded = html.unescape(text)
        if decoded == text:
            return False
        text = decoded
    return True


def table_runs_code(text: str) -> bool:
    """True when a table's cells could run code in the page that shows them."""
    if "<" not in text:
        return False
    for seen in (text, text.replace('"', "")):  # as written, and with CSV quoting undone
        opening = _TABLE_OPENING.search(seen)
        if opening is None:
            continue
        if _TABLE_ELEMENT.search(seen, opening.start()) or _HANDLER.search(
            seen, opening.end()
        ):
            return True
    return False


def _body(response) -> bytes:
    if getattr(response, "streaming", False):
        data = b"".join(response.streaming_content)
        response.streaming_content = [data]
        return data
    return response.content


def _text(response, limit=MAX_DIAGRAM_BYTES) -> str:
    data = _body(response)
    if len(data) > limit:
        raise ValueError("file too large to check")
    text = data.decode("utf-8", errors="replace")
    if "json" in response.get("Content-Type", ""):
        answer = json.loads(text)
        content = answer.get("content") if isinstance(answer, dict) else None
        return content if isinstance(content, str) else ""
    return text


def withhold_active_diagrams(view):
    """Wrap a view that serves a file's content; its path is an URL argument."""

    @functools.wraps(view)
    def guarded(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        path = str((list(kwargs.values()) or list(args) or [""])[0]).rstrip("/").lower()
        if (
            response.status_code != 200
            or not path.endswith(DIAGRAM_SUFFIXES + TABLE_SUFFIXES)
            or request.GET.get("download", "").lower() == "true"
        ):
            return response
        try:
            if path.endswith(TABLE_SUFFIXES):
                active = table_runs_code(_text(response, MAX_TABLE_BYTES))
            else:
                active = runs_code(_text(response))
        except Exception:  # noqa: BLE001 - unreadable: closed
            logger.exception("file could not be checked")
            active = True
        if not active:
            return response
        logger.warning("file with program code withheld")
        return JsonResponse(
            {
                "success": False,
                "error": "This file contains program code and is not shown. "
                "Your file is unchanged; you can download it.",
            }
        )

    return guarded


# EOF
