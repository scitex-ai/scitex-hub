"""One model round of a pane turn, and the step log of a turn.

Split out of turn.py (size); turn.py re-exports every name here. Each round
is logged as a ``models.AssistantStep`` (time, provider usage); so is each
check of the gates (:func:`_check`: scitex_way.py, finish_gate.py).
"""

from __future__ import annotations

import asyncio
import logging
import time
from threading import Event
from typing import AsyncIterator

from asgiref.sync import sync_to_async

from . import reply_end, transport
from .actions import ActionContext
from .cached_tokens import cached_tokens
from .errors import error_event, waiting_event
from .reply_limit import (  # noqa: F401  (re-exported)
    DEFAULT_MAX_REPLY_TOKENS,
    reply_budget,
    reply_limit,
)
from .round_stream import RoundStream

logger = logging.getLogger(__name__)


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
    entry,
    conversation,
    ctx,
    *,
    tools=None,
    waits: asyncio.Queue | None = None,
    came: RoundStream | None = None,
    **sampling,
) -> dict:
    """One model round, logged with its duration and the provider's usage.

    Each wait on the provider's per-minute limit is put on ``waits``.
    """
    started = time.monotonic()
    status = "failed"
    message: dict = {}
    loop = asyncio.get_running_loop()

    stop = Event()
    waited = [0.0]

    def on_wait(seconds: float) -> None:
        waited[0] += seconds
        if waits is not None and not stop.is_set():
            loop.call_soon_threadsafe(waits.put_nowait, seconds)

    try:
        message = await asyncio.to_thread(
            transport.complete,
            entry,
            conversation,
            tools=tools,
            on_wait=on_wait,
            stop=stop,
            **sampling,
            max_tokens=reply_limit(entry),
            came=came,
        )
        # A request longer than the model can read was refused.
        refused = (message.get("cut_off") or {}).get("refused")
        status = "too_large" if refused else "ok"
        return message
    except transport.TransportError as exc:
        # rate_limited / too_large / timeout / unavailable / provider
        status = exc.category
        raise
    finally:
        # Cancelling to_thread alone would leave its worker free to ask again.
        stop.set()
        if came is not None and came.out_of_time:
            status = "timeout"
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
                cached_tokens=cached_tokens(usage),
            )


async def _round(
    entry,
    conversation,
    ctx,
    language,
    *,
    tools=None,
    meter=None,
    seconds=None,
    **sampling,
):
    """One model round as events: ``waiting`` while the provider's limit is
    waited out, then ``("message", message)``; a TransportError is raised.

    After *seconds* the round is stopped, and its message is what had come of a
    streamed one, marked as cut off by time (reply_end.py).

    *sampling* is ``temperature`` for :func:`transport.complete` (second_try.py).

    *meter* (context_usage.ContextMeter) adds the round's ``context_usage``:
    estimated while it runs, then as the provider counted it."""
    measured = bool(tools)
    if meter and (event := meter.started(conversation, tools=measured)):
        yield event
    waits: asyncio.Queue = asyncio.Queue()
    came = RoundStream()
    task = asyncio.create_task(
        _complete(
            entry, conversation, ctx, tools=tools, waits=waits, came=came, **sampling
        )
    )
    until = None if seconds is None else time.monotonic() + seconds
    getter = None
    try:
        while True:
            getter = asyncio.create_task(waits.get())
            done, _pending = await asyncio.wait(
                {task, getter},
                timeout=None if until is None else max(0.0, until - time.monotonic()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                came.out_of_time = True
                limit = reply_limit(entry)
                yield (
                    "message",
                    transport.as_cut_off(entry, came.message(), limit, reply_end.TIME),
                )
                return
            if getter in done:
                yield waiting_event(getter.result(), language)
                continue
            getter.cancel()
            while not waits.empty():
                yield waiting_event(waits.get_nowait(), language)
            # A refused round is measured too: its size may be why.
            message = {} if task.exception() else task.result()
            usage = message.get("usage")
            if meter and (
                event := meter.finished(conversation, tools=measured, usage=usage)
            ):
                yield event
            yield ("message", task.result())
            return
    finally:
        # Nobody listens any more (or the round ended): neither task goes on.
        children = [task] if getter is None else [task, getter]
        for child in children:
            if not child.done():
                child.cancel()
        await asyncio.gather(*children, return_exceptions=True)


def _count(value) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


async def _streamed(
    entry, messages, language=None, meter=None, seconds=None, **sampling
) -> AsyncIterator[dict]:
    """The events of a plain streamed answer; after *seconds* it is stopped, and
    what came stays (``cut_off`` by time)."""
    if meter and (started := meter.started(messages, tools=False)):
        yield started
    stop = Event()
    limit = reply_limit(entry, streamed=True)
    events = transport.stream(entry, messages, max_tokens=limit, stop=stop, **sampling)
    pending, visible = None, False
    until = None if seconds is None else time.monotonic() + seconds
    try:
        while True:
            pending = asyncio.create_task(asyncio.to_thread(next, events, None))
            left = None if until is None else max(0.0, until - time.monotonic())
            # Waiting does not cancel it: a generator is not closed mid-read.
            done, _pending = await asyncio.wait({pending}, timeout=left)
            if not done:
                yield transport.cut_off(entry, limit, reply_end.TIME, visible=visible)
                yield {"type": "done"}
                return
            event = pending.result()
            pending = None
            if event is None:
                return
            if event["type"] == "waiting":
                yield waiting_event(event.get("seconds") or 0, language)
                continue
            if event["type"] == "usage":
                usage = event["usage"]
                if meter and (
                    counted := meter.finished(messages, tools=False, usage=usage)
                ):
                    yield counted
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
            if event["type"] == "chunk":
                visible = visible or bool(event["text"].strip())
            yield event
            if event["type"] == "done":
                return
    finally:
        stop.set()
        if pending is None:
            events.close()
        else:
            # A disconnected browser must not close a generator mid-read.
            pending.add_done_callback(lambda _task: events.close())


async def _check(ctx, entry, name: str, status: str, unmet: list, tool: str = ""):
    """Log one ``check`` step of the gates (scitex_way, finish_gate)."""
    arguments = {"unmet": unmet, **({"tool": tool} if tool else {})}
    await sync_to_async(_record)(
        ctx, entry, kind="check", name=name, status=status, arguments=arguments
    )


# EOF
