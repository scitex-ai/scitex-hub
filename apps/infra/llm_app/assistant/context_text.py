"""The text the AI was given for one pane turn, in the order it was given.

Operator, 2026-12-18 (uid 2821): what fills the AI's context must be open to
inspection down to the text itself, in the order it is sent, the fixed prompt
included. The context meter (:mod:`.context_usage`) shows the amounts; this is
the ``context_text`` stream event with the text of the turn's first request::

    {"type": "context_text", "sections": [
        {"part": "instructions", "text": "You are ..."},
        {"part": "tools", "text": "figrecipe_plt_line: ...", "count": 9},
        {"part": "history", "role": "user", "text": "..."},
        {"part": "note", "text": "Earlier messages ..."},
        {"part": "message", "role": "user", "text": "..."}]}

Only for the user who asked, and only for this turn: neither the event nor
its text is stored or logged here. What a tool answers later in the turn is
shown with its step. A section longer than :data:`MAX_SECTION_CHARS` is cut and
says by how much (``cut``).
"""

from __future__ import annotations

from .context_usage import _never_breaks_the_turn

#: The stream event's type.
CONTEXT_TEXT = "context_text"
MAX_SECTION_CHARS = 60_000
#: All sections together; the oldest turns lose their text first.
MAX_TOTAL_CHARS = 400_000


def _text(content) -> str:
    """A message's text; an attached image is named, never copied."""
    if isinstance(content, str):
        return content
    parts = content if isinstance(content, list) else []
    return "\n".join(
        "[image]" if part.get("type") == "image_url" else str(part.get("text") or "")
        for part in parts
    )


def _section(part: str, text: str, **more) -> dict:
    section = {"part": part, "text": text[:MAX_SECTION_CHARS], **more}
    if len(text) > MAX_SECTION_CHARS:
        section["cut"] = len(text) - MAX_SECTION_CHARS
    return section


def _within_total(sections: list[dict]) -> list[dict]:
    """*sections* with the text of the oldest turns dropped until they fit."""
    size = sum(len(section["text"]) for section in sections)
    for section in sections:
        if size <= MAX_TOTAL_CHARS:
            break
        if section["part"] == "history":
            size -= len(section["text"])
            section["cut"] = section.get("cut", 0) + len(section["text"])
            section["text"] = ""
    return sections


@_never_breaks_the_turn
def context_text_event(messages: list[dict], actions=()) -> dict | None:
    """The event for *messages*, the turn's first request, and its tools."""
    if not messages:
        return None
    sections = [_section("instructions", _text(messages[0].get("content")))]
    if actions:
        listing = [action.tool()["function"] for action in actions]
        text = "\n\n".join(f"{tool['name']}: {tool['description']}" for tool in listing)
        sections.append(_section("tools", text, count=len(listing)))
    for position, message in enumerate(messages[1:], start=1):
        role, text = message.get("role"), _text(message.get("content"))
        if role == "system":
            sections.append(_section("note", text))
        elif position == len(messages) - 1:
            sections.append(_section("message", text, role=role))
        else:
            sections.append(_section("history", text, role=role))
    return {"type": CONTEXT_TEXT, "sections": _within_total(sections)}


# EOF
