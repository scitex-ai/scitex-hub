"""One assistant turn on a listed destination: text, or app actions then text.

Events are the chat stream's own (``chunk``, ``tool_start``, ``tool_end``,
``error``) plus:

* ``open`` - a same-site page the pane opens for the user after an action
  such as ``live_paper_open``;
* ``confirm`` - a destructive action the model asked for, NOT run: the pane
  shows a Confirm button that sends the next message with its ``token``.

``tool_end`` carries the step's ``status`` (ok, failed, running,
needs_confirmation), ``duration_ms`` and, when the result has a page, ``url``.
A step still working when the pane stops waiting is ``running``, never
``failed``: its ``note`` says so in the user's language, the model is told not
to run it again, and its logged step gets the real outcome once it finishes.
Every model round and action is logged as a ``models.AssistantStep`` (time,
provider usage), and a turn is bounded by ``SCITEX_HUB_ASSISTANT_MAX_STEPS``
actions, ``SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS`` per action (longer for
an action that declares ``timeout_seconds``, up to
``SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS``) and
``SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS`` for the whole turn. A reply
that claims a done action on a turn that called no tool is not shown as done
(reply_check.py).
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

from . import transport
from .actions import (
    ActionContext,
    ActionResult,
    AssistantAction,
    is_safe_open_url,
)
from .destinations import AssistantDestination
from .errors import error_event, waiting_event
from .reply_check import NO_TOOL_CLAIM, claims_done, no_tool_called_line
from .step_events import (  # noqa: F401  (re-exported)
    MAX_RETURNED_URLS,
    _start_event,
    _step_events,
    returned_urls,
)
from .step_runner import (  # noqa: F401  (re-exported)
    DEFAULT_STEP_MAX_TIMEOUT_SECONDS,
    DEFAULT_STEP_TIMEOUT_SECONDS,
    StepRun,
    status_of,
    step_limit,
    still_running,
)
from .turn_texts import (  # noqa: F401  (re-exported)
    ACTION_RULES,
    actions_prompt,
    confirm_texts,
    confirm_wait_note,
    identity_line,
    model_switch_note,
    results_note,
)

logger = logging.getLogger(__name__)

#: Actions one turn may run, its per-action and whole-turn time limits.
DEFAULT_MAX_STEPS = 8
DEFAULT_TURN_TIMEOUT_SECONDS = 600


def _limit(name: str, default: int) -> int:
    try:
        value = int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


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


def _record(ctx: ActionContext, entry, **fields):
    """Log one step (models.AssistantStep) and return it; a logging failure
    never fails the turn (None)."""
    from apps.infra.llm_app.models import AssistantStep

    step = None
    try:
        step = AssistantStep.objects.create(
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
    return step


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


async def _run_step(
    action, ctx, entry, arguments, language: str | None = None
) -> tuple[ActionResult, str, int]:
    """Run one action within its time limit (step_runner.step_limit); log it.

    A step still working at the limit is ``running``, not failed: the pane
    stops waiting, and the worker writes its real outcome to the log entry.
    """
    limit = step_limit(action)
    run = StepRun(action, ctx, arguments)
    worker = asyncio.ensure_future(sync_to_async(run.work, thread_sensitive=False)())
    done, _pending = await asyncio.wait({worker}, timeout=limit)
    if worker in done:
        result = worker.result()
        status = status_of(result)
    else:
        result, status = still_running(limit, language), "running"
    elapsed = int((time.monotonic() - run.started) * 1000)
    link = result.link_url if is_safe_open_url(result.link_url) else ""
    logged = await sync_to_async(_record)(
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
    if status == "running":
        await sync_to_async(run.gave_up)(logged)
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
    # Whether any tool was called this turn: a reply claiming "done" without
    # one is not shown as done (reply_check.py).
    called = confirmed is not None
    try:
        if confirmed is not None:
            action, arguments = confirmed
            yield _start_event(action.title, action)
            result, status, elapsed = await _run_step(
                action, ctx, entry, arguments, language
            )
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
                    "content": result.for_model(entry.result_budget()),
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
                text = message.get("content") or ""
                if not called and claims_done(text):
                    # Replaced, not followed: a copied count would still read
                    # as this turn's result (reply_check.py).
                    await sync_to_async(_record)(
                        ctx, entry, kind="check", name=NO_TOOL_CLAIM, status="replaced"
                    )
                    text = no_tool_called_line(language)
                yield {"type": "chunk", "text": text}
                yield {"type": "done"}
                return
            called = True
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
                        action, ctx, entry, arguments, language
                    )
                    steps += 1
                for event in _step_events(label, result, status, elapsed, action, ctx):
                    yield event
                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(call.get("id") or ""),
                        "content": result.for_model(entry.result_budget()),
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
