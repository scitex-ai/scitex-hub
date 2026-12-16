"""One assistant turn on a listed destination: text, or app actions then text.

Events are the chat stream's own (``chunk``, ``tool_start``, ``tool_end``,
``error``) plus ``open``: a same-site page the pane opens for the user after an
action such as ``live_paper_open``.
"""

from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from asgiref.sync import sync_to_async
from django.db import close_old_connections

from . import transport
from .actions import (
    ActionContext,
    ActionResult,
    AssistantAction,
    is_safe_open_url,
    run_action,
)
from .destinations import AssistantDestination

#: Rounds of tool calls in one turn before the model must answer in text.
MAX_ROUNDS = 4


def identity_line(entry: AssistantDestination) -> str:
    """Who the assistant is, from the destination actually used.

    Without it an open-weights model introduces itself as whatever its
    training says ("an AI created by OpenAI"), which is wrong in the pane.
    """
    return (
        f"You are the SciTeX assistant. This conversation runs on {entry.label} "
        f"(model {entry.model}, provided by {entry.provider}). If asked who or "
        "which AI you are, say exactly that; never claim to be made by another "
        "company or to be another model."
    )


def actions_prompt(actions: list[AssistantAction]) -> str:
    """The rule that makes the model act instead of instructing the user."""
    if not actions:
        return ""
    lines = [
        "You can do these for the user yourself, with your tools:",
        *(f"- {a.app}: {a.title}" for a in actions),
        "When the user asks for one of them (in any language), call the tool; "
        "do not tell the user to click or do it themselves. For several steps "
        "(for example compile the PDF, then open it in Live Paper) call the "
        "tools in order. After a tool, say briefly what happened. These "
        "actions need no confirmation: run them when asked.",
    ]
    return "\n".join(lines)


def _run_in_worker(action, ctx, arguments) -> ActionResult:
    try:
        return run_action(action, ctx, arguments)
    finally:
        close_old_connections()


async def _streamed(entry, messages) -> AsyncIterator[dict]:
    events = transport.stream(entry, messages)
    pending = None
    try:
        while True:
            pending = asyncio.create_task(asyncio.to_thread(next, events, None))
            event = await asyncio.shield(pending)
            pending = None
            if event is None:
                return
            yield event
            if event["type"] in ("done", "error"):
                return
    finally:
        if pending is None:
            events.close()
        else:
            # A disconnected browser must not close a generator mid-read.
            pending.add_done_callback(lambda _task: events.close())


def _arguments(call: dict) -> object:
    raw = (call.get("function") or {}).get("arguments") or "{}"
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        return None


async def assistant_events(
    entry: AssistantDestination,
    messages: list[dict],
    *,
    ctx: ActionContext | None = None,
    actions: list[AssistantAction] | None = None,
) -> AsyncIterator[dict]:
    """Stream one turn; tools only when the destination accepts them."""
    actions = actions or []
    if not (entry.tools and actions and ctx is not None):
        async for event in _streamed(entry, messages):
            yield event
        return
    by_name = {action.name: action for action in actions}
    tools = [action.tool() for action in actions]
    conversation = list(messages)
    try:
        for _round in range(MAX_ROUNDS):
            message = await asyncio.to_thread(
                transport.complete, entry, conversation, tools=tools
            )
            calls = [c for c in message.get("tool_calls") or [] if isinstance(c, dict)]
            if not calls:
                yield {"type": "chunk", "text": message.get("content") or ""}
                yield {"type": "done"}
                return
            conversation.append(
                {
                    "role": "assistant",
                    "content": message.get("content"),
                    "tool_calls": calls,
                }
            )
            for call in calls:
                name = (call.get("function") or {}).get("name")
                action = by_name.get(name)
                label = action.title if action else str(name)[:64]
                yield {"type": "tool_start", "name": label}
                if action is None:
                    result = ActionResult({"ok": False, "error": "Unknown action."})
                else:
                    result = await sync_to_async(
                        _run_in_worker, thread_sensitive=False
                    )(action, ctx, _arguments(call))
                yield {"type": "tool_end", "name": label}
                if result.open_url and is_safe_open_url(result.open_url):
                    yield {
                        "type": "open",
                        "url": result.open_url,
                        "label": result.open_label or label,
                    }
                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(call.get("id") or ""),
                        "content": result.for_model(),
                    }
                )
        message = await asyncio.to_thread(transport.complete, entry, conversation)
        yield {"type": "chunk", "text": message.get("content") or ""}
        yield {"type": "done"}
    except transport.TransportError as exc:
        yield {"type": "error", "error": str(exc)}


# EOF
