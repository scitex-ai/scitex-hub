"""One model round of a pane turn, and the step log of a turn.

Split out of turn.py (size); turn.py re-exports every name here. Each round
is logged as a ``models.AssistantStep`` (time, provider usage); so is each
check of the gates (:func:`_check`: scitex_way.py, finish_gate.py).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import AsyncIterator

from asgiref.sync import sync_to_async
from django.conf import settings

from . import transport, turn_record
from .actions import ActionContext
from .errors import error_event, waiting_event

logger = logging.getLogger(__name__)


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


async def _still_allowed(entry) -> None:
    """Before every request: a revoked approval ends the turn here."""
    if entry.asked_by is not None:
        if not await sync_to_async(entry.approved_for)(entry.asked_by):
            raise transport.TransportError(category="approval_required")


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

    sent = None
    try:
        await _still_allowed(entry)
        sent = await turn_record.sending(entry, conversation, tools)
        message = await asyncio.to_thread(
            transport.complete,
            entry,
            conversation,
            tools=tools,
            on_wait=on_wait,
            max_tokens=reply_budget(),
        )
        await turn_record.received(entry, sent, message)
        status = "ok"
        return message
    except transport.TransportError as exc:
        # rate_limited / too_large / timeout / unavailable / provider
        status = exc.category
        await turn_record.failed(entry, sent, exc)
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


async def _round(entry, conversation, ctx, language, *, tools=None, meter=None):
    """One model round as events: ``waiting`` while the provider's limit is
    waited out, then ``("message", message)``; a TransportError is raised.

    *meter* (context_usage.ContextMeter) adds the round's ``context_usage``:
    estimated while it runs, then as the provider counted it."""
    measured = bool(tools)
    if meter and (event := meter.started(conversation, tools=measured)):
        yield event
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
        # A refused round is measured too: its size may be why.
        message = {} if task.exception() else task.result()
        usage = message.get("usage")
        if meter and (
            event := meter.finished(conversation, tools=measured, usage=usage)
        ):
            yield event
        yield ("message", task.result())
        return


def _count(value) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


async def _streamed(entry, messages, language=None, meter=None) -> AsyncIterator[dict]:
    if meter and (started := meter.started(messages, tools=False)):
        yield started
    try:
        await _still_allowed(entry)
    except transport.TransportError as exc:
        yield error_event(exc, language)
        return
    # Last, so a browser that leaves at the estimate has no request on record.
    sent = await turn_record.sending(entry, messages, streamed=True)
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
            if event["type"] == "usage":
                usage = event["usage"]
                if meter and (
                    counted := meter.finished(messages, tools=False, usage=usage)
                ):
                    yield counted
                continue
            if event["type"] == "error":
                failure = transport.TransportError(
                    category=event.get("category") or "provider",
                    status=event.get("status"),
                    retry_after=event.get("retry_after"),
                    detail=event.get("detail") or "",
                )
                await turn_record.failed(entry, sent, failure)
                yield error_event(failure, language)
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


async def _check(ctx, entry, name: str, status: str, unmet: list, tool: str = ""):
    """Log one ``check`` step of the gates (scitex_way, finish_gate)."""
    arguments = {"unmet": unmet, **({"tool": tool} if tool else {})}
    await sync_to_async(_record)(
        ctx, entry, kind="check", name=name, status=status, arguments=arguments
    )


# EOF
