"""Which tools do what a person wants: one search for the chat and for MCP.

An AI gets a few tools and this search instead of the description of every tool
(on dev, 2026-12-24: 229 tools, about 104,000 tokens). It says what it wants to do
and gets the 3 to 8 best tools with their whole description.

The search compares words (:mod:`.find_words`) with a tool's name, title, facts
(:mod:`.tool_facts`) and description; a word few tools have counts more. No model
is asked: it costs nothing, gives the same answer every time, and no text leaves
the server.

It never decides what a person may use. The caller passes the tools this person
may use now (the chat's ``toolset_for``, the key's MCP tools) and only those are
searched.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Iterable

from .find_words import asked, names_a_thing, stem, words
from .tool_facts import Facts

FIND, USE, USE_READING = "find_tools", "use_tool", "use_reading_tool"

LEAST, MOST = 3, 8
#: A result this much worse than the best is left out (beyond :data:`LEAST`).
CLOSE = 0.45
#: Characters of one answer: the best tools whole, the next ones by name.
ANSWER_CHARS = 16_000

#: What the further words of one thing said add to its best one.
BESIDE = 0.2

#: What a tool counts that needs the id of something another tool finds.
LATER = 0.8
#: Ids a person knows: a path, a project's name.
_KNOWN_IDS = frozenset({"file_id", "project_id"})

#: What a word counts by where the tool has it.
IN_NAME, IN_TITLE, IN_FACTS, IN_TEXT = 3.0, 2.0, 2.0, 1.0
#: Words of the name that only say which package it is.
_PACKAGES = frozenset({"hub", "plt", "figrecipe", "fr", "stx", "web", "sdk"})


@dataclasses.dataclass(frozen=True)
class Tool:
    """One tool as the search reads it and as an AI is told of it."""

    name: str
    title: str
    description: str
    parameters: dict = dataclasses.field(default_factory=dict)
    facts: Facts = Facts()
    #: What it does in everyday words, where its title is a technical one.
    plain: str = ""
    #: The person confirms it before it runs.
    asks_first: bool = False
    #: The tool that runs it, where there is more than one (MCP).
    run_with: str = ""
    #: The AI has it already: named, not described again.
    at_hand: bool = False

    def told(self) -> dict:
        """What the AI reads: enough to call it."""
        if self.at_hand:
            return {
                "name": self.name,
                "note": "one of your own tools: call it directly",
            }
        said = {
            "name": self.name,
            "description": self.description or self.title,
            "arguments": self.parameters,
            **self.facts.as_dict(),
        }
        if self.run_with:
            said["run_with"] = self.run_with
        if self.asks_first:
            said["user_confirms_first"] = True
        return said


def _twin(name: str, names: frozenset[str]) -> str:
    """The FigRecipe tool of *names* that *name* is another name of, or *name*.

    A workspace with an umbrella server before scitex 2.31 lists FigRecipe a second
    time as ``plt_*`` (``plt_plt_bar``, later ``plt_bar``) and its ``fr_`` tools a
    third time as ``plt_stx_*``.
    """
    if not name.startswith("plt_"):
        return name
    rest = name.removeprefix("plt_")
    if rest.startswith("stx_"):
        owns = (f"figrecipe_fr_{rest.removeprefix('stx_')}",)
    else:
        owns = (f"figrecipe_{rest}", f"figrecipe_{name}")
    return next((own for own in owns if own in names), name)


def once(tools: Iterable[Tool]) -> list[Tool]:
    """*tools* without the second names of the same tool."""
    pool = list(tools)
    names = frozenset(tool.name for tool in pool)
    return [tool for tool in pool if _twin(tool.name, names) == tool.name]


def _weights(tool: Tool) -> dict[str, float]:
    """The words of *tool*, each with the best place it stands in."""
    found: dict[str, float] = {}
    name = [stem(w) for w in tool.name.split("_") if w not in _PACKAGES]
    facts = tool.facts
    for place, some in (
        (IN_TEXT, words(tool.description)),
        (IN_TEXT, [stem(w) for w in facts.needs]),
        (IN_FACTS, [stem(w) for w in (*facts.about, *facts.makes)]),
        (IN_TITLE, words(f"{tool.title.replace('_', ' ')} {tool.plain}")),
        (IN_NAME, name),
    ):
        for word in some:
            found[word] = max(found.get(word, 0), place)
    return found


def _needs_an_id(tool: Tool) -> bool:
    required = tool.parameters.get("required") or ()
    return any(r.endswith("_id") and r not in _KNOWN_IDS for r in required)


def ranked(want: str, tools: Iterable[Tool]) -> list[tuple[float, Tool]]:
    """``(score, tool)`` of the tools that fit *want*, the best first."""
    pool = once(tools)
    named = {t.name: t for t in pool}
    if (exact := named.get(want.strip())) is not None:
        return [(1.0, exact)]
    groups = asked(want)
    weighed = [(_weights(tool), tool) for tool in pool]
    rare = {
        word: math.log(
            1 + len(pool) / (1 + sum(1 for has, _t in weighed if word in has))
        )
        for word in {word for group in groups for word in group}
    }
    found = []
    things = [group for group in groups if names_a_thing(group)]
    for has, tool in weighed:
        if things and not any(word in has for group in things for word in group):
            continue  # 「文献を探す」 is not for a tool that lists something else
        score = 0.0
        for group in groups:
            fits = sorted(
                (
                    weight * has[word] * rare[word]
                    for word, weight in group.items()
                    if word in has
                ),
                reverse=True,
            )
            # One thing said is one hit; its other words only add a little.
            score += sum(fits[:1]) + BESIDE * sum(fits[1:])
        if _needs_an_id(tool):
            score *= LATER  # it needs what another tool finds first
        # Among equals the shorter name: the plain tool before its variants.
        found.append((score, -len(tool.name), tool))
    found.sort(key=lambda row: row[:2], reverse=True)
    return [(score, tool) for score, _length, tool in found if score > 0]


def best(want: str, tools: Iterable[Tool]) -> list[Tool]:
    """The 3 to 8 tools that fit *want* best; [] when none fits at all."""
    found = ranked(want, tools)
    if not found:
        return []
    top = found[0][0]
    return [
        tool
        for place, (score, tool) in enumerate(found[:MOST])
        if place < LEAST or score >= CLOSE * top
    ]


def subjects(tools: Iterable[Tool]) -> list[str]:
    """What *tools* are about, the most frequent first."""
    count: dict[str, int] = {}
    for tool in once(tools):
        for word in tool.facts.about[:1]:
            count[word] = count.get(word, 0) + 1
    return sorted(count, key=lambda word: (-count[word], word))


def answer(want: str, tools: Iterable[Tool], *, use: str) -> dict:
    """The answer of ``find_tools``. *use* says how a found tool is called."""
    pool = list(tools)
    if not want.strip():
        return {"ok": False, "error": "Say in `want` what you want to do."}
    found = best(want, pool)
    if not found:
        return {
            "ok": True,
            "tools": [],
            "note": "No tool fits these words. Try other words, or tell the user "
            "that this cannot be done here. There are tools about: "
            + ", ".join(subjects(pool)),
        }
    whole, by_name, left = [], [], ANSWER_CHARS
    for tool in found:
        told = tool.told()
        size = len(json.dumps(told, ensure_ascii=False))
        if whole and size > left:
            by_name.append({"name": tool.name, "title": tool.title})
            continue
        left -= size
        whole.append(told)
    said = {"ok": True, "tools": whole, "how": use}
    if by_name:
        said["also"] = by_name
        said["also_note"] = f"For one of these, call {FIND} with its name."
    return said


def meant(name: str, arguments) -> tuple[str, object]:
    """The tool a call is for and its arguments: a call through ``use_tool`` or
    ``use_reading_tool`` is a call of the tool it names. Any other call, and one
    that names none, is returned as it is."""
    if name not in (USE, USE_READING) or not isinstance(arguments, dict):
        return name, arguments
    real = arguments.get("name")
    if not isinstance(real, str) or real in ("", USE, USE_READING):
        return name, arguments
    return real, arguments.get("arguments") or {}


#: The argument of ``find_tools``.
WANT = {
    "type": "object",
    "properties": {
        "want": {
            "type": "string",
            "description": "What you want to do, in a few words of any language "
            "('box plot of two groups', '文献を探す'), or a tool's exact name.",
        }
    },
    "required": ["want"],
}
#: The arguments of ``use_tool``.
CALL = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "The found tool's name."},
        "arguments": {
            "type": "object",
            "description": "Its arguments, as its description says.",
        },
    },
    "required": ["name", "arguments"],
}


# EOF
