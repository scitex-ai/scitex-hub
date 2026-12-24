"""The free messages' turn: four whole steps, else one plain answer of the AI.

On scitex.ai a new person has no list of AIs, only the free messages: a few a
day, one call of a provider each, no tools. The whole steps of ``small_tools``
need no AI, so they work here too: a clear order ("compare the groups of this
table") takes ONE message, whatever happens inside, and nothing is sent to the
provider. Everything else goes to the AI as before, with a short system text that
knows the four steps.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import aclosing
from decimal import Decimal
from functools import partial

from asgiref.sync import sync_to_async
from django.utils import translation
from django.utils.translation import gettext as _

from apps.infra.llm_app.assistant import user_notes
from apps.infra.llm_app.assistant.chat_only import chat_only
from apps.infra.llm_app.assistant.errors import waiting_event
from apps.infra.llm_app.assistant.finish_gate import FinishGate
from apps.infra.llm_app.assistant.small_tools import setup, unfinished
from apps.infra.llm_app.assistant.turn import _run_step
from apps.infra.llm_app.funded_chat.service import (
    FundedChatDenied,
    FundedChatService,
    ProviderResult,
)
from apps.infra.llm_app.views.chat_managed import _action_context, _chat_messages
from apps.infra.llm_app.views.chat_prompt import request_context

#: How long a busy provider is waited for: when it names no seconds, and at most.
UNNAMED_WAIT_SECONDS, LONGEST_WAIT_SECONDS = 5, 45
#: What ``funded_chat.errors`` says when the provider named none.
_UNNAMED = 60


def _seconds_until_a_second_try(exc: FundedChatDenied) -> int | None:
    """Seconds after which a busy provider is asked once more by itself, or None.

    A refused try took no message and cost nothing. The person's own limit has no
    ``support_id``: waiting it out is not ours to decide.
    """
    if exc.category != "rate_limit" or not exc.support_id:
        return None
    seconds = exc.retry_after_seconds or _UNNAMED
    if seconds == _UNNAMED:
        return UNNAMED_WAIT_SECONDS
    return seconds if seconds <= LONGEST_WAIT_SECONDS else None


def _take_one_message(user, config, idempotency_key: str, prompt: str) -> None:
    """Take one free message for a step that costs no provider call.

    Raises ``FundedChatDenied`` as a message to the AI would (none left, address
    not confirmed). The day's money for the provider does not matter here.
    """
    body = json.dumps({"step": prompt}, ensure_ascii=False).encode("utf-8")
    nothing = ProviderResult("", 0, 0, Decimal("0"))
    try:
        FundedChatService(config=config).execute(
            user,
            idempotency_key=idempotency_key,
            request_body=body[: config.max_request_bytes],
            provider_call=lambda *_given: nothing,
        )
    except FundedChatDenied as exc:
        if exc.category != "insufficient_balance":
            raise


def _messages_left(user, config, language) -> dict:
    """The ``allowance`` event: how many free messages are left now, for the line
    above the message box (it was written when the page was opened)."""
    now = FundedChatService(config=config).snapshot(user)
    with translation.override(language):
        text = _("%(n)s of %(total)s free messages left today") % {
            "n": now.remaining,
            "total": now.total,
        }
    return {"type": "allowance", "remaining": now.remaining, "text": text}


async def funded_events(request, data, idempotency_key, config, destination, ask):
    """The events of one free message. ``ask(messages, key, config, destination)``
    is the one call of the provider (``chat._execute_funded_chat``)."""
    language = translation.get_language()
    prompt, small_text = str(data.get("prompt") or ""), ""
    begins, turn, notes = not data.get("history"), None, []
    if not await sync_to_async(chat_only)(request.user) and setup.is_on():
        context = request_context(data)
        ctx = await sync_to_async(_action_context)(request, context)
        ctx.destination = destination.model
        with translation.override(language):
            prepared = await sync_to_async(setup.prepare)(
                ctx, prompt, small=True, time_zone=data.get("time_zone")
            )
        if prepared.answer:
            yield {"type": "chunk", "text": prepared.answer}
            yield {"type": "done"}
            return
        turn, notes = prepared.turn, unfinished.notes_of(ctx)
        actions = await sync_to_async(setup.toolbox)(ctx, [], language)
        if unfinished.may_go_on(ctx, actions):
            await sync_to_async(_take_one_message)(
                request.user, config, idempotency_key, prompt
            )
            run = partial(_run_step, ctx=ctx, entry=destination, language=language)
            gate = FinishGate([], actions)
            steps = unfinished.steps(ctx, actions, run, gate, language)
            async with aclosing(steps) as events:
                async for event in events:
                    yield event
            own = user_notes.followed_by(unfinished.own_words(ctx, language), notes)
            yield {"type": "chunk", "text": own}
            if hint := setup.lines_under(turn, begins=begins):
                yield {"type": "hint", "text": hint}
            yield await sync_to_async(_messages_left)(request.user, config, language)
            yield {"type": "done"}
            return
        free = await sync_to_async(FundedChatService(config=config).snapshot)(
            request.user
        )
        small_text = await sync_to_async(setup.system_text)(
            ctx,
            "SciTeX AI",
            context,
            language=language,
            tools=False,
            free=(max((free.remaining or 0) - 1, 0), free.total),
        )
        data = {
            **data,
            "prompt": prepared.prompt,
            "history": setup.recent(data.get("history")),
        }
    messages = await _chat_messages(
        data, request.user, can_act=False, small_text=small_text
    )
    send = sync_to_async(ask, thread_sensitive=True)
    try:
        result = await send(messages, idempotency_key, config, destination)
    except FundedChatDenied as exc:
        seconds = _seconds_until_a_second_try(exc)
        if seconds is None:
            raise
        yield waiting_event(seconds, language)
        await asyncio.sleep(seconds)
        again = f"{idempotency_key[:190]}-again"
        result = await send(messages, again, config, destination)
    yield {"type": "chunk", "text": user_notes.followed_by(result.text, notes)}
    if result.cut_off is not None:
        yield result.cut_off
    if turn is not None and (hint := setup.lines_under(turn, begins=begins)):
        yield {"type": "hint", "text": hint}
    yield await sync_to_async(_messages_left)(request.user, config, language)


async def funded_answer(*args) -> dict:
    """The same turn for a client that reads no stream."""
    text, tools_used, cut_off = "", [], None
    async for event in funded_events(*args):
        if event["type"] == "chunk":
            text += event["text"]
        elif event["type"] == "tool_start":
            tools_used.append(event["name"])
        elif event["type"] == "cut_off":
            cut_off = event
    return {"text": text, "tools_used": tools_used, "cut_off": cut_off}


# EOF
