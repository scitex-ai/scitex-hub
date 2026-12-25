"""How much of the model's context one pane turn uses, and what uses it.

Operator, 2026-12-22 (uid 3546): the pane shows how much context the AI is
using and what consumes it. A :class:`ContextMeter` measures the requests of
one turn where they are assembled (turn.py, turn_rounds.py) and gives the
``context_usage`` stream event::

    {"type": "context_usage", "used": 4100, "source": "provider",
     "window": 131072, "destination": <id>, "label": "Groq", "images": 0,
     "parts": {"instructions": .., "skill": .., "tools": .., "history": ..,
               "message": .., "tool_results": ..},
     "tools": {"offered": 9, "available": 474,
               "groups": [{"name": "figrecipe", "tools": 6, "tokens": ..}]}}

* ``used`` is the provider's own ``prompt_tokens`` (``source: "provider"``)
  once it answered with one, else the sum of the estimates (``"estimate"``).
* ``parts`` are always estimates; they are scaled so they add up to ``used``.
* ``window`` is the destination's ``context_window()``, and absent when that is
  not configured: a limit is never guessed.
* ``history_left_out`` (only when not 0): the oldest turns of the conversation
  that did not fit this model's history budget, so it did not see them.
* Of a turn's requests the largest is reported: the closing one carries no
  tool definitions and would hide what the turn really needed.

The browser saves the event with the answer (``ChatMessage.context_usage``,
bounded by :func:`clean_context_usage`), so a reload shows it again.
"""

from __future__ import annotations

import functools
import json
import logging

logger = logging.getLogger(__name__)

#: The stream event's type.
CONTEXT_USAGE = "context_usage"
#: What a request is made of, in the order the pane lists it.
PARTS = ("instructions", "skill", "tools", "history", "message", "tool_results")
#: Bytes of a tool definition's JSON per provider token. Recorded on dev,
#: 2026-12-22: 128 definitions, about 195 KB, were 24230 prompt tokens on Groq
#: (8.05; see ``destinations.DEFAULT_TOOL_TOKENS``). The budgets keep their
#: conservative three bytes per token: only what is displayed is calibrated.
TOOL_BYTES_PER_TOKEN = 8
#: Bytes of plain text per token. Counted with gpt-oss's tokenizer (o200k),
#: 2026-12-22: 4.06 for a pane's system text and messages, 4.0 for the
#: Japanese catalogue.
TEXT_BYTES_PER_TOKEN = 4
#: Tokens an attached image is counted at: OpenAI's published formula for a
#: 1024 x 1024 image (85 + 4 tiles x 170). Its base64 text is not what counts.
IMAGE_TOKENS = 765
#: Tool packages named one by one; the rest are summed under "".
MAX_GROUPS = 5

_MAX_TOKENS = 100_000_000
_MAX_TEXT = 200


def _tokens(text: str) -> int:
    return -(-len(text.encode("utf-8")) // TEXT_BYTES_PER_TOKEN)


def _message_tokens(message: dict) -> tuple[int, int]:
    """``(tokens, images)`` of one message: its text, tool calls and images."""
    content, tokens, images = message.get("content"), 0, 0
    if isinstance(content, str):
        tokens = _tokens(content)
    for part in content if isinstance(content, list) else ():
        if part.get("type") == "image_url":
            images += 1
        else:
            tokens += _tokens(str(part.get("text") or ""))
    if message.get("tool_calls"):
        tokens += _tokens(json.dumps(message["tool_calls"], ensure_ascii=False))
    return tokens + images * IMAGE_TOKENS, images


def _page_text(system: str) -> str:
    """The part of the page guide that describes the user's page: from where
    they are to the answer rules ("" for an app's own prompt)."""
    from apps.infra.llm_app.page_context import (
        GUIDE_RULES,
        MAX_GUIDE_CHARS,
        USER_IS_ON,
    )

    _, found, rest = system.partition(USER_IS_ON)
    # A guide cut to its limit may have lost its rules.
    guide = rest[:MAX_GUIDE_CHARS]
    return found + guide.partition(GUIDE_RULES.partition("\n")[0])[0]


def _scaled(sizes: list[int], total: int) -> list[int]:
    """*sizes* in proportion, as whole numbers that add up to *total*."""
    whole = sum(sizes)
    if not whole:
        return [0] * len(sizes)
    scaled = [size * total // whole for size in sizes]
    # The remainder goes to the entries that lost most by rounding down.
    by_loss = sorted(range(len(sizes)), key=lambda i: -(sizes[i] * total % whole))
    for i in by_loss[: total - sum(scaled)]:
        scaled[i] += 1
    return scaled


def _never_breaks_the_turn(measure):
    """The meter only displays: a fault in it is logged, never the user's error."""

    @functools.wraps(measure)
    def guarded(*args, **kwargs):
        try:
            return measure(*args, **kwargs)
        except Exception:
            logger.exception("the context usage of a turn could not be measured")
            return None

    return guarded


class ContextMeter:
    """Measures the requests of one turn to *entry*.

    *messages* are the turn's first request (``views.chat_managed``): the
    system text, the earlier turns, the new message; what a later request
    adds is this turn's tool work. *actions* are the tools sent, of
    *available* the page could offer. *skill* is the skill section of the
    system text.
    """

    def __init__(self, entry, messages, actions=(), *, available=0, skill=""):
        self.entry = entry
        self.base = len(messages)
        self.available = max(available, len(actions))
        self._groups: dict[str, list[int]] = {}
        for action in actions:
            group = self._groups.setdefault(action.package or action.app, [0, 0])
            definition = json.dumps(action.tool(), ensure_ascii=False).encode()
            group[0] += 1
            group[1] += -(-len(definition) // TOOL_BYTES_PER_TOKEN)
        self._skill = skill
        self._peak = 0
        self._sent: dict = {}
        #: Older turns that did not fit (set by :func:`turn_meter`).
        self.history_left_out = 0

    @_never_breaks_the_turn
    def started(self, conversation: list[dict], *, tools: bool) -> dict | None:
        """The estimate shown while the turn's first request is answered."""
        if self._peak:
            return None
        self._sent = self._event(conversation, tools, None)
        return self._sent

    @_never_breaks_the_turn
    def finished(
        self, conversation: list[dict], *, tools: bool, usage: dict | None = None
    ) -> dict | None:
        """The request as answered (or refused: no *usage*); ``None`` when an
        earlier request of the turn was larger, or nothing new is known."""
        counted = (usage or {}).get("prompt_tokens")
        if not isinstance(counted, int) or isinstance(counted, bool) or counted <= 0:
            counted = None
        event = self._event(conversation, tools, counted)
        if event["used"] < self._peak:
            return None
        self._peak = event["used"]
        news, self._sent = event != self._sent, event
        return event if news else None

    def _parts(self, conversation: list[dict], tools: bool) -> tuple[dict, int]:
        parts, images = dict.fromkeys(PARTS, 0), 0
        for position, message in enumerate(conversation):
            tokens, shown = _message_tokens(message)
            images += shown
            role = message.get("role")
            if role == "system":
                part = "instructions"
            elif position >= self.base:
                part = "tool_results"
            else:
                part = "message" if position == self.base - 1 else "history"
            parts[part] += tokens
        system = str(conversation[0].get("content") or "") if conversation else ""
        skill = self._skill if self._skill in system else ""
        for part, text in (("skill", skill), ("message", _page_text(system))):
            moved = min(_tokens(text), parts["instructions"])
            parts[part] += moved
            parts["instructions"] -= moved
        if tools:
            parts["tools"] = sum(tokens for _, tokens in self._groups.values())
        return parts, images

    def _event(self, conversation, tools: bool, counted: int | None) -> dict:
        parts, images = self._parts(conversation, tools)
        used = counted or sum(parts.values())
        parts = dict(zip(PARTS, _scaled(list(parts.values()), used)))
        groups = self._groups if tools else {}
        event = {
            "type": CONTEXT_USAGE,
            "used": used,
            "source": "provider" if counted else "estimate",
            "destination": self.entry.id,
            "label": self.entry.label,
            "images": images,
            "parts": parts,
            "tools": {
                "offered": sum(count for count, _ in groups.values()),
                "available": self.available,
                "groups": _ranked(groups, parts["tools"]),
            },
        }
        window = self.entry.context_window()
        if window > 0:
            event["window"] = window
        if self.history_left_out:
            event["history_left_out"] = self.history_left_out
        return event


def _ranked(groups: dict[str, list[int]], total: int) -> list[dict]:
    """The costliest packages, then the others as one, adding up to *total*."""
    order = sorted(groups.items(), key=lambda item: -item[1][1])
    rows = [(name, count, tokens) for name, (count, tokens) in order[:MAX_GROUPS]]
    rest = [sizes for _, sizes in order[MAX_GROUPS:]]
    if rest:
        rows.append(("", sum(c for c, _ in rest), sum(t for _, t in rest)))
    tokens = _scaled([row[2] for row in rows], total)
    return [
        {"name": name, "tools": count, "tokens": size}
        for (name, count, _), size in zip(rows, tokens)
    ]


@_never_breaks_the_turn
def turn_meter(
    entry, context: dict, messages, actions, *, available: int, history_left_out: int = 0
):
    """The meter of one pane turn (sync: the page's skill is read from disk)."""
    from .app_prompt import skill_text
    from .skill_budget import small_budget
    from .skill_reader import reader_namespaces

    # The text the system prompt was built with (chat_managed._chat_messages).
    skill = skill_text(
        context,
        namespaces=reader_namespaces(actions),
        compact=small_budget(entry),
    )
    meter = ContextMeter(entry, messages, actions, available=available, skill=skill)
    meter.history_left_out = history_left_out
    return meter


def _count(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("not a count")
    if not 0 <= value <= _MAX_TOKENS:
        raise ValueError("count out of range")
    return value


def clean_context_usage(value) -> dict:
    """The usage a saved chat message carries, checked; ``{}`` when it is not one."""
    try:
        tools = value["tools"]
        usage = {
            "used": _count(value["used"]),
            "source": "provider" if value["source"] == "provider" else "estimate",
            "destination": str(value["destination"])[:_MAX_TEXT],
            "label": str(value["label"])[:_MAX_TEXT],
            "images": _count(value["images"]),
            "parts": {name: _count(value["parts"][name]) for name in PARTS},
            "tools": {
                "offered": _count(tools["offered"]),
                "available": _count(tools["available"]),
                "groups": [
                    {
                        "name": str(group["name"])[:_MAX_TEXT],
                        "tools": _count(group["tools"]),
                        "tokens": _count(group["tokens"]),
                    }
                    for group in tools["groups"][: MAX_GROUPS + 1]
                ],
            },
        }
        if "window" in value:
            usage["window"] = _count(value["window"])
        if value.get("history_left_out"):
            usage["history_left_out"] = _count(value["history_left_out"])
    except (KeyError, TypeError, ValueError):
        return {}
    return usage


# EOF
