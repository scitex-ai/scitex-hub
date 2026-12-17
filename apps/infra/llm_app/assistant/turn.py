"""One assistant turn on a listed destination: text, or app actions then text.

Events are the chat stream's own (``chunk``, ``tool_start``, ``tool_end``,
``error``) plus:

* ``open`` - a same-site page the pane opens for the user after an action
  such as ``live_paper_open``;
* ``confirm`` - a destructive action the model asked for, NOT run: the pane
  shows a Confirm button that sends the next message with its ``token``.

``tool_end`` carries the step's ``status`` (ok, failed, timeout,
needs_confirmation), ``duration_ms`` and, when the result has a page, ``url``.
Every model round and action is logged as a ``models.AssistantStep`` (time,
provider usage), and a turn is bounded by ``SCITEX_HUB_ASSISTANT_MAX_STEPS``
actions, ``SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS`` per action and
``SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS`` for the whole turn.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from typing import AsyncIterator

from asgiref.sync import sync_to_async
from django.conf import settings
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
from .errors import error_event, waiting_event

logger = logging.getLogger(__name__)

#: Actions one turn may run, its per-action and whole-turn time limits.
DEFAULT_MAX_STEPS = 8
DEFAULT_STEP_TIMEOUT_SECONDS = 120
DEFAULT_TURN_TIMEOUT_SECONDS = 600


def _limit(name: str, default: int) -> int:
    try:
        value = int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def model_switch_note(entry) -> str:
    """The one system line a newly selected model gets (history is kept)."""
    return (
        f"The user switched the AI model to {entry.label}; continue the conversation."
    )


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
    one_app = len({a.app for a in actions}) == 1 and any(a.operation for a in actions)
    lines = [
        "You can do these for the user yourself, with your tools:",
        # On an app page: the app's own plain step names, not "<App>: ...".
        *(f"- {a.title}" if one_app else f"- {a.app}: {a.title}" for a in actions),
        "When the user asks for one of them (in any language), call the tool; "
        "do not tell the user to click or do it themselves. For several steps "
        "(for example compile the PDF, then open it in Live Paper) call the "
        "tools in order, passing ids from earlier results. After a tool, say "
        "briefly what happened. An action that deletes or overwrites data, or "
        "makes something visible to others (publish, submit, send), answers "
        "needs_confirmation: the user confirms it with the button in the pane, "
        "so tell them that and do not call it again in the same answer. A "
        "question back (for example 'publish?') is not a yes. When the user asks "
        "again later for such an action, call the tool again so a new Confirm "
        "button appears; never refer them to an earlier button.",
        *ACTION_RULES,
    ]
    return "\n".join(lines)


#: App-agnostic rules for every pane turn that has tools (rehearsal 2,
#: 2026-12-17): no invented UI, look before saying "missing", verify numbers,
#: do rather than instruct, and never act beyond what was asked.
ACTION_RULES = (
    "Rules:",
    "- Only run actions the user asked for or confirmed in this conversation. "
    "Never publish, submit, send or share anything on your own initiative; "
    "offer it and wait for the user's yes.",
    "- When the user asks for an action that needs confirming (publish, "
    "submit, delete ...), call its tool at once: the pane then shows the "
    "Confirm button, which is the user's yes. Do not ask for a yes in text "
    "first; that asks twice.",
    "- Before saying that data, a file or a result is missing, call a tool "
    "that reads or looks it up, if one exists, and answer from its result.",
    "- Never accept a number, date or name the user states as fact without "
    "checking it with a tool when one can; say what the tool found.",
    "- Prefer doing over instructing: if a tool can do it, do it instead of "
    "describing steps.",
    "- Do not name tabs, buttons or menus unless they appear in the page "
    "information you were given; refer to results by their links instead.",
    "- When a tool returns a link, give it as a Markdown link to exactly the "
    "address the tool returned, with link text in the user's language that "
    "says what it is; never paste a bare path, and never write a placeholder "
    "instead of the address.",
    "- Describe what you do in this app's own plain terms (what the user gets: "
    "an article, a PDF, a table). Do not name the components or services that "
    "run behind it (for example a typesetting engine or a paper viewer) unless "
    "the user asks how it works.",
)


#: The reply budget of one pane round. Groq counts it in the per-minute limit
#: before anything is generated, and pane answers are short.
DEFAULT_MAX_REPLY_TOKENS = 1000


def reply_budget() -> int:
    """``SCITEX_HUB_ASSISTANT_MAX_REPLY_TOKENS`` (default 1000)."""
    try:
        value = int(
            getattr(
                settings,
                "SCITEX_HUB_ASSISTANT_MAX_REPLY_TOKENS",
                DEFAULT_MAX_REPLY_TOKENS,
            )
        )
    except (TypeError, ValueError):
        return DEFAULT_MAX_REPLY_TOKENS
    return value if value > 0 else DEFAULT_MAX_REPLY_TOKENS


def confirm_texts(action, label: str, language: str | None) -> dict:
    """The confirm card's question and button, in the user's language."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    with translation.override(language or translation.get_language()):
        if action.destructive:
            question = _("“%(task)s” deletes or overwrites data. Run it?")
        else:
            question = _("“%(task)s” makes the result visible to others. Run it?")
        return {
            "question": question % {"task": label},
            "button": _("Run: %(task)s") % {"task": label},
        }


#: Most addresses one step's result passes to the pane.
MAX_RETURNED_URLS = 50


def returned_urls(data, found: list | None = None) -> list[str]:
    """Every http(s) or /apps/ address in a step's result, in order, once."""
    found = [] if found is None else found
    if isinstance(data, dict):
        for value in data.values():
            returned_urls(value, found)
    elif isinstance(data, (list, tuple)):
        for value in data:
            returned_urls(value, found)
    elif isinstance(data, str) and (
        data.startswith(("http://", "https://", "/apps/")) and " " not in data
    ):
        if data not in found and len(found) < MAX_RETURNED_URLS:
            found.append(data)
    return found


def confirm_wait_note(language: str | None) -> str:
    """The last round of a turn that asked the user to confirm (no tools)."""
    from apps.infra.llm_app.page_context import LANGUAGE_NAMES

    code = (language or "en").split("-")[0].lower()
    name = LANGUAGE_NAMES.get(code, code)
    return (
        f"The user was asked to confirm in the pane. In {name}, say in one or "
        "two sentences what will happen and that the Confirm button below runs "
        "it; say what the other steps produced, if any. Call no tools."
    )


def results_note(language: str | None) -> str:
    """Asked of the model after its tools ran: report what they produced.

    Rehearsal 5: after a build, a model answered with the page's other
    actions (and in English); the user needs what was made, from the result.
    """
    from apps.infra.llm_app.page_context import LANGUAGE_NAMES

    code = (language or "en").split("-")[0].lower()
    name = LANGUAGE_NAMES.get(code, code)
    return (
        f"Now answer the user in {name}: say what the steps above produced, "
        "taken from their results: the files, links and numbers they made "
        "(give links exactly as returned) and anything they could not do. "
        "Do not list what else this page or app offers unless the user asked."
    )


def _run_in_worker(action, ctx, arguments) -> ActionResult:
    try:
        return run_action(action, ctx, arguments)
    finally:
        close_old_connections()


def _record(ctx: ActionContext, entry, **fields) -> None:
    """Log one step (models.AssistantStep); a logging failure never fails the turn."""
    from apps.infra.llm_app.models import AssistantStep

    try:
        AssistantStep.objects.create(
            user=ctx.user,
            turn_id=ctx.turn_id,
            project_ref=ctx.project_ref,
            destination=f"{entry.provider}:{entry.model}"[:200],
            **fields,
        )
    except Exception:  # noqa: BLE001 - measurement must not break the answer
        logger.exception("assistant step not recorded")
    logger.info(
        "assistant step user=%s turn=%s kind=%s name=%s status=%s ms=%s",
        getattr(ctx.user, "pk", None),
        ctx.turn_id,
        fields.get("kind"),
        fields.get("name"),
        fields.get("status"),
        fields.get("duration_ms"),
    )


async def _complete(
    entry, conversation, ctx, *, tools=None, waits: asyncio.Queue | None = None
) -> dict:
    """One model round, logged with its duration and the provider's usage.

    Each wait on the provider's per-minute limit is put on ``waits``.
    """
    started = time.monotonic()
    status = "failed"
    message: dict = {}
    loop = asyncio.get_running_loop()

    waited = [0.0]

    def on_wait(seconds: float) -> None:
        waited[0] += seconds
        if waits is not None:
            loop.call_soon_threadsafe(waits.put_nowait, seconds)

    try:
        message = await asyncio.to_thread(
            transport.complete,
            entry,
            conversation,
            tools=tools,
            on_wait=on_wait,
            max_tokens=reply_budget(),
        )
        status = "ok"
        return message
    except transport.TransportError as exc:
        # rate_limited / too_large / timeout / unavailable / provider
        status = exc.category
        raise
    finally:
        if waited[0]:
            usage = message.get("usage") or {}
            logger.info(
                "assistant round waited %.1f s on %s's per-minute limit: "
                "tokens in=%s out=%s status=%s",
                waited[0],
                entry.provider,
                usage.get("prompt_tokens"),
                usage.get("completion_tokens"),
                status,
            )
        if ctx is not None:
            usage = message.get("usage") or {}
            await sync_to_async(_record)(
                ctx,
                entry,
                kind="model",
                name=entry.model[:128],
                status=status,
                duration_ms=int((time.monotonic() - started) * 1000),
                input_tokens=_count(usage.get("prompt_tokens")),
                output_tokens=_count(usage.get("completion_tokens")),
            )


async def _round(entry, conversation, ctx, language, *, tools=None):
    """One model round as events: ``waiting`` while the provider's limit is
    waited out, then ``("message", message)``; a TransportError is raised."""
    waits: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(
        _complete(entry, conversation, ctx, tools=tools, waits=waits)
    )
    while True:
        getter = asyncio.create_task(waits.get())
        done, _pending = await asyncio.wait(
            {task, getter}, return_when=asyncio.FIRST_COMPLETED
        )
        if getter in done:
            yield waiting_event(getter.result(), language)
            continue
        getter.cancel()
        while not waits.empty():
            yield waiting_event(waits.get_nowait(), language)
        yield ("message", task.result())
        return


def _count(value) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


async def _streamed(entry, messages, language=None) -> AsyncIterator[dict]:
    events = transport.stream(entry, messages)
    pending = None
    try:
        while True:
            pending = asyncio.create_task(asyncio.to_thread(next, events, None))
            event = await asyncio.shield(pending)
            pending = None
            if event is None:
                return
            if event["type"] == "waiting":
                yield waiting_event(event.get("seconds") or 0, language)
                continue
            if event["type"] == "error":
                yield error_event(
                    transport.TransportError(
                        category=event.get("category") or "provider",
                        retry_after=event.get("retry_after"),
                    ),
                    language,
                )
                return
            yield event
            if event["type"] == "done":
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


async def _run_step(action, ctx, entry, arguments) -> tuple[ActionResult, str, int]:
    """Run one action within the step time limit; log it."""
    limit = _limit(
        "SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS", DEFAULT_STEP_TIMEOUT_SECONDS
    )
    started = time.monotonic()
    try:
        result = await asyncio.wait_for(
            sync_to_async(_run_in_worker, thread_sensitive=False)(
                action, ctx, arguments
            ),
            timeout=limit,
        )
        status = "ok" if result.ok else "failed"
    except asyncio.TimeoutError:
        # The worker thread cannot be killed; the pane stops waiting for it.
        result = ActionResult(
            {"ok": False, "error": f"The step did not finish within {limit} s."}
        )
        status = "timeout"
    elapsed = int((time.monotonic() - started) * 1000)
    link = result.link_url if is_safe_open_url(result.link_url) else ""
    await sync_to_async(_record)(
        ctx,
        entry,
        kind="action",
        name=action.name,
        app=action.app[:64],
        status=status,
        duration_ms=elapsed,
        arguments=arguments if isinstance(arguments, dict) else {},
        result_url=link[:500],
    )
    return result, status, elapsed


async def _ask_confirmation(action, ctx, entry, arguments) -> str:
    """Store the destructive call unrun; the token lets the user confirm it."""
    token = secrets.token_urlsafe(24)
    await sync_to_async(_record)(
        ctx,
        entry,
        kind="action",
        name=action.name,
        app=action.app[:64],
        status="needs_confirmation",
        arguments=arguments if isinstance(arguments, dict) else {},
        confirm_token=token,
    )
    return token


def _start_event(label: str, action: AssistantAction | None) -> dict:
    """``tool_start``: the short title, and the full summary for the tag's hover."""
    start = {"type": "tool_start", "name": label}
    if action is not None and action.summary and action.summary != label:
        start["summary"] = action.summary
    return start


def _step_events(
    label: str,
    result: ActionResult,
    status: str,
    elapsed: int,
    action: AssistantAction | None = None,
    ctx: ActionContext | None = None,
):
    """``tool_end`` (plus ``open``). A completed app operation also names its
    package, operation id and project, so the pane can tell the app page
    beside it to refresh (``scitex:assistant-step-done``, stream-handler.ts)."""
    end = {"type": "tool_end", "name": label, "status": status, "duration_ms": elapsed}
    if result.link_url and is_safe_open_url(result.link_url):
        end["url"] = result.link_url
    # The addresses the step really returned: the only foreign links the
    # answer may carry (a model once invented "https://your-domain.com/...").
    found = returned_urls(result.data)
    if found:
        end["urls"] = found
    if status == "ok" and action is not None and action.operation:
        end["package"] = action.package
        end["operation"] = action.operation
        end["project"] = ctx.project_ref if ctx is not None else ""
    yield end
    if result.open_url and is_safe_open_url(result.open_url):
        yield {
            "type": "open",
            "url": result.open_url,
            "label": result.open_label or label,
        }


async def assistant_events(
    entry: AssistantDestination,
    messages: list[dict],
    *,
    ctx: ActionContext | None = None,
    actions: list[AssistantAction] | None = None,
    confirmed: tuple[AssistantAction, dict] | None = None,
    language: str | None = None,
) -> AsyncIterator[dict]:
    """Stream one turn; tools only when the destination accepts them.

    ``confirmed`` is a destructive call the user has just confirmed in the
    pane: it runs first, as the user's own step, then the model continues.
    ``language`` is the user's, for the error sentence (errors.py).
    """
    actions = actions or []
    if not (entry.tools and actions and ctx is not None):
        async for event in _streamed(entry, messages, language):
            yield event
        return
    by_name = {action.name: action for action in actions}
    tools = [action.tool() for action in actions]
    conversation = list(messages)
    max_steps = _limit("SCITEX_HUB_ASSISTANT_MAX_STEPS", DEFAULT_MAX_STEPS)
    deadline = time.monotonic() + _limit(
        "SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS", DEFAULT_TURN_TIMEOUT_SECONDS
    )
    steps = 0
    noted = False  # the results note is asked for once per turn
    # One Confirm card per turn: once the user is asked, the turn ends with text
    # (rehearsal 7: a model called publish six times in one turn).
    asked = False
    try:
        if confirmed is not None:
            action, arguments = confirmed
            yield _start_event(action.title, action)
            result, status, elapsed = await _run_step(action, ctx, entry, arguments)
            steps += 1
            for event in _step_events(
                action.title, result, status, elapsed, action, ctx
            ):
                yield event
            conversation += [
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "confirmed",
                            "type": "function",
                            "function": {
                                "name": action.name,
                                "arguments": json.dumps(arguments),
                            },
                        }
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": "confirmed",
                    "content": result.for_model(),
                },
            ]
        rounds = 0
        # Rounds are bounded too: unknown or unconfirmed calls run no step.
        while steps < max_steps and rounds <= max_steps and time.monotonic() < deadline:
            rounds += 1
            async for event in _round(entry, conversation, ctx, language, tools=tools):
                if isinstance(event, tuple):
                    message = event[1]
                else:
                    yield event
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
                arguments = _arguments(call)
                yield _start_event(label, action)
                if action is None:
                    result = ActionResult({"ok": False, "error": "Unknown action."})
                    status, elapsed = "failed", 0
                elif steps >= max_steps or time.monotonic() >= deadline:
                    result = ActionResult(
                        {"ok": False, "error": "Not run: this turn's step limit."}
                    )
                    status, elapsed = "refused", 0
                elif action.needs_confirmation and asked:
                    result = ActionResult(
                        {
                            "ok": False,
                            "needs_confirmation": True,
                            "error": "Already waiting for the user's Confirm in "
                            "the pane; not asked again.",
                        }
                    )
                    status, elapsed = "needs_confirmation", 0
                elif action.needs_confirmation:
                    asked = True
                    token = await _ask_confirmation(action, ctx, entry, arguments)
                    yield {
                        "type": "confirm",
                        "token": token,
                        "name": label,
                        "app": action.app,
                        "arguments": arguments if isinstance(arguments, dict) else {},
                        **confirm_texts(action, label, language),
                    }
                    result = ActionResult(
                        {
                            "ok": False,
                            "needs_confirmation": True,
                            "error": "Not run yet: the user was asked to confirm "
                            "it in the pane.",
                        }
                    )
                    status, elapsed = "needs_confirmation", 0
                else:
                    result, status, elapsed = await _run_step(
                        action, ctx, entry, arguments
                    )
                    steps += 1
                for event in _step_events(label, result, status, elapsed, action, ctx):
                    yield event
                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(call.get("id") or ""),
                        "content": result.for_model(),
                    }
                )
            if asked:
                break
            if not noted:
                conversation.append(
                    {"role": "system", "content": results_note(language)}
                )
                noted = True
        conversation.append(
            {
                "role": "system",
                "content": confirm_wait_note(language)
                if asked
                else "The step or time limit of this turn is reached: "
                "say what was done and what is left for the next message.",
            }
        )
        async for event in _round(entry, conversation, ctx, language):
            if isinstance(event, tuple):
                message = event[1]
            else:
                yield event
        yield {"type": "chunk", "text": message.get("content") or ""}
        yield {"type": "done"}
    except transport.TransportError as exc:
        yield error_event(exc, language)


# EOF
