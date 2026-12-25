"""A large AI gets a few tools and one to find the others.

Dev, 2026-12-24: a person with a project may use 229 tools, about 104,000 tokens
of descriptions. The pane sent the 57 to 96 that fitted the words of the message
(28,000 to 44,000 tokens), another set for every message. Tool definitions stand
before everything else in a request, so a provider's prompt cache was of no use.

Now each request of a conversation carries the same definitions in the same
order (:func:`offer`):

1. the whole steps (``small_tools``): compare a table, write the results into the
   paper, make the PDF, look up where a number comes from;
2. the project's files and the person's projects (:data:`AT_HAND`), the skill
   reader;
3. ``find_tools`` and ``use_tool``;
4. on the page of an app that brings its own steps, those steps instead of 1.

``find_tools`` answers with the 3 to 8 tools that fit, their descriptions whole
(:mod:`apps.infra.hub_api.find_tools`). The answer stands at the end of the
conversation, so what a provider has cached stays valid. ``use_tool`` runs one.

Nothing is decided here about what a person may use. The search gets the tools
``actions.toolset_for`` found usable, and the turn takes a ``use_tool`` call apart
first (:func:`meant`): the arguments, the material's grade, the SciTeX way, the
Confirm button, the time limit and the log all see the real tool.

An AI with a small limit keeps its few steps (``small_tools.setup``), and one
whose size is not known keeps ``tool_budget``.
"""

from __future__ import annotations

import dataclasses
from functools import partial

from django.conf import settings
from django.utils import translation
from django.utils.translation import gettext, gettext_noop

from apps.infra.hub_api import find_tools as search
from apps.infra.hub_api import tool_facts

from .actions import ActionContext, ActionResult, AssistantAction
from .call_arguments import whole_arguments
from .skill_budget import TOOL_NAME as SKILL_READ
from .skill_budget import small_budget

FIND, USE = search.FIND, search.USE
#: Searches one answer may make.
MAX_SEARCHES = 6
#: The Hub operations every conversation needs, by tool name, in this order.
AT_HAND = (
    "hub_files_list",
    "hub_files_get",
    "hub_files_create",
    "hub_files_update",
    "hub_projects_list",
    "hub_projects_create",
)
_FIND_TITLE = gettext_noop("Look for a tool")
_USE_TITLE = gettext_noop("Use a tool")
_FIND_TEXT = (
    "Finds the tools for anything your other tools do not do: figures of every "
    "kind, statistics, literature, datasets, claims, the web, reviews, moving or "
    "deleting files. Answers the best 3 to 8 with their arguments. Read-only."
)
_USE_TEXT = (
    f"Runs a tool that {FIND} found. Take the name and the arguments from its "
    "description there."
)
_SKILL_TEXT = (
    "Read one page of a SciTeX package's skill (the packages and their index are "
    "in the system text). No name: the package's SKILL.md. Read-only. A long page "
    "comes in parts: call again with next_offset."
)


@dataclasses.dataclass(frozen=True)
class Offer:
    """What one turn has: the tools it sends, and those it can find."""

    sent: list[AssistantAction]
    found: list[AssistantAction]


def is_on(entry) -> bool:
    """Whether *entry*'s AI searches for its tools: a large one, unless
    ``SCITEX_HUB_ASSISTANT_FIND_TOOLS`` is off."""
    if entry is None or not entry.tools or small_budget(entry):
        return False
    return bool(getattr(settings, "SCITEX_HUB_ASSISTANT_FIND_TOOLS", True))


def _definition(name: str, text: str, parameters: dict) -> dict:
    return {
        "type": "function",
        "function": {"name": name, "description": text, "parameters": parameters},
    }


def described(action: AssistantAction, *, at_hand: bool = False) -> search.Tool:
    """*action* as the search reads it."""
    return search.Tool(
        name=action.name,
        title=action.title,
        description=action.description,
        parameters=action.parameters,
        facts=facts_of(action),
        plain=tool_facts.PLAIN.get(action.operation or action.name, ""),
        asks_first=action.needs_confirmation,
        at_hand=at_hand,
    )


def _operations() -> dict:
    """Every admitted operation by its id: their facts are derived from them."""
    from scitex_sdk.app.api_mcp import tool_specs
    from scitex_sdk.app.api_serve import admitted_plugins

    from apps.infra.hub_api import HUB_REF

    plugins = [*admitted_plugins([HUB_REF]), *admitted_plugins()]
    return {
        spec.operation.operation_id: spec.operation
        for _ref, plugin in plugins
        for spec in tool_specs(plugin)
    }


def facts_of(action: AssistantAction, operations: dict | None = None):
    """The facts of *action* (:mod:`apps.infra.hub_api.tool_facts`)."""
    if action.facts is not None:
        return action.facts
    if action.operation:
        op = (_operations() if operations is None else operations).get(action.operation)
        if op is not None:
            return tool_facts.of_operation(op)
    return tool_facts.of_workspace_tool(
        action.name, changes=action.needs_edit, destructive=action.destructive
    )


def _find(tools: list, ctx: ActionContext, arguments: dict) -> ActionResult:
    said = search.answer(
        str(arguments.get("want") or ""),
        tools,
        use=f"Call {USE} with the name and the arguments.",
    )
    # Whole descriptions: cut ones could not be called.
    return ActionResult(said, result_chars=2 * search.ANSWER_CHARS)


def _nothing_named(_ctx: ActionContext, _arguments: dict) -> ActionResult:
    return ActionResult({"ok": False, "error": unknown(True)})


def unknown(searching: bool) -> str:
    """What the AI reads after a call of a tool it does not have."""
    if not searching:
        return "Unknown action."
    return f"There is no such tool here. Look for one with {FIND}."


def _searching(tools: list, language: str | None) -> list[AssistantAction]:
    with translation.override(language or translation.get_language()):
        find, use = gettext(_FIND_TITLE), gettext(_USE_TITLE)
    return [
        AssistantAction(
            name=FIND,
            app="SciTeX",
            title=find,
            description=_FIND_TEXT,
            run=partial(_find, tools),
            parameters=search.WANT,
            needs_project=False,
            definition=_definition(FIND, _FIND_TEXT, search.WANT),
        ),
        AssistantAction(
            name=USE,
            app="SciTeX",
            title=use,
            description=_USE_TEXT,
            run=_nothing_named,
            parameters=search.CALL,
            needs_project=False,
            definition=_definition(USE, _USE_TEXT, search.CALL),
        ),
    ]


def _same_on_every_page(reader: AssistantAction) -> AssistantAction:
    """The skill reader without the page's own list of packages in its
    definition; the list is in the system text, and a wrong name is refused."""
    properties = dict(reader.parameters["properties"])
    properties["package"] = {"type": "string"}
    parameters = {**reader.parameters, "properties": properties}
    definition = _definition(SKILL_READ, _SKILL_TEXT, parameters)
    return dataclasses.replace(reader, definition=definition)


def offer(ctx: ActionContext, usable: list, language: str | None) -> Offer:
    """The tools of this turn. *usable*: all this person may use on this page."""
    from .app_operations import operation_actions
    from .small_tools.setup import whole_steps

    by_name = {action.name: action for action in usable}
    own = {action.name for action in operation_actions(ctx)}
    page_steps = [action for action in usable if action.name in own]
    steps = [] if page_steps else whole_steps(ctx, language)
    at_hand = [by_name[name] for name in AT_HAND if name in by_name]
    reader = [
        _same_on_every_page(action) for action in usable if action.name == SKILL_READ
    ]
    first = [*steps, *at_hand, *reader]
    sent = {action.name for action in [*first, *page_steps]}
    others = [action for action in usable if action.name not in sent]
    operations = _operations()
    tools = [
        described(
            dataclasses.replace(action, facts=facts_of(action, operations)),
            at_hand=action.name in sent,
        )
        for action in [*first, *page_steps, *others]
        if action.name != SKILL_READ
    ]
    return Offer([*first, *_searching(tools, language), *page_steps], others)


def meant(call: dict) -> dict:
    """*call*, or the call of the real tool a ``use_tool`` call asks for."""
    function = call.get("function") or {}
    if function.get("name") != USE:
        return call
    given = whole_arguments(function.get("arguments"))
    name, arguments = search.meant(USE, given)
    if name == USE:
        return call  # cut off, or no tool named: the turn says so
    return {**call, "function": {"name": name, "arguments": arguments}}


def as_sent(action: AssistantAction, arguments: dict, sent: list) -> tuple[str, dict]:
    """``(name, arguments)`` of a call of *action* with the tools of *sent*."""
    if any(a.name == action.name for a in sent):
        return action.name, arguments
    return USE, {"name": action.name, "arguments": arguments}


def search_limit_result() -> ActionResult:
    """The result of a search past :data:`MAX_SEARCHES`."""
    return ActionResult(
        {
            "ok": False,
            "refused": "tool_search_limit",
            "error": f"Not searched: this answer's {MAX_SEARCHES} searches are used. "
            "Use a tool you have found, or say what cannot be done.",
        }
    )


def more_line(found: list[AssistantAction]) -> str:
    """The system text's line about the tools that are not listed ("" = none)."""
    if not found:
        return ""
    operations = _operations()
    tools = [
        described(dataclasses.replace(a, facts=facts_of(a, operations))) for a in found
    ]
    return (
        f"You have {len(search.once(tools))} more tools, about: "
        f"{', '.join(search.subjects(tools))}. Before you say that something cannot "
        f"be done here, look for a tool with {FIND}, then run it with {USE}. A tool "
        "named elsewhere in this text that is not in your list is called the same way."
    )


# EOF
