"""One assistant turn on a listed destination: text, or app actions then text.

Events are the chat stream's own (``chunk``, ``tool_start``, ``tool_end``,
``error``) plus:

* ``open`` - a same-site page the pane opens for the user after an action
  such as ``live_paper_open``;
* ``context_usage`` - how much context the turn used, and what used it
  (context_usage.py);
* ``replace`` - the text that stands in place of every ``chunk`` before it: a
  streamed reply whose values were read nowhere is taken back;
* ``cut_off`` - the answer ended before the model was done: the pane's own
  sentence, and the words of its Continue button (reply_end.py);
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
``SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS`` for the whole turn. Code that
is not the SciTeX way does not run (scitex_way.py), the code a container tool
wrote is linted where it ran (lint_feedback.py), and the final reply passes
the finish gate (finish_gate.py) or the same model is asked again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from collections import Counter
from contextlib import aclosing
from functools import partial
from typing import AsyncIterator

from asgiref.sync import sync_to_async
from django.conf import settings

from . import tool_search, transport, user_notes
from .actions import (
    ActionContext,
    ActionResult,
    AssistantAction,
    is_safe_open_url,
)
from .call_arguments import read_call, sendable
from .confirmed_numbers import UNCHECKED_NUMBER
from .destinations import AssistantDestination
from .errors import error_event
from .finish_gate import FINISH_GATE, FinishGate
from .number_check import INVENTED_DATA, NumberSources
from .reply_check import NO_TOOL_CLAIM, invented_data_line, without_step_lines
from .reply_end import (
    CUT_OFF,
    LIMIT,
    call_not_run,
    cut_off_event,
    nothing_to_read,
)
from .scitex_way import SCITEX_WAY_BLOCK, refusal
from .second_try import SecondTry
from .skill_budget import TOOL_NAME as SKILL_READ
from .skill_budget import is_read, read_cap, read_limit_result
from .small_tools import unfinished
from .step_events import (  # noqa: F401  (re-exported)
    MAX_RETURNED_URLS,
    _start_event,
    _step_events,
    returned_urls,
)
from .step_records import step_detail
from .step_runner import (  # noqa: F401  (re-exported)
    DEFAULT_STEP_MAX_TIMEOUT_SECONDS,
    DEFAULT_STEP_TIMEOUT_SECONDS,
    StepRun,
    status_of,
    step_limit,
    still_running,
)
from .step_titles import shown_title
from .turn_rounds import (  # noqa: F401  (re-exported)
    DEFAULT_MAX_REPLY_TOKENS,
    _check,
    _complete,
    _count,
    _record,
    _round,
    _streamed,
    reply_budget,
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
#: What the last round has at least, to say what was done.
CLOSING_SECONDS = 60


def _limit(name: str, default: int) -> int:
    try:
        value = int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


#: How often a running step is looked at for what it does now.
PROGRESS_SECONDS = 0.5


async def _run_step(
    action, ctx, entry, arguments, language: str | None = None
) -> AsyncIterator[dict | tuple[ActionResult, str, int]]:
    """Run one action within its time limit (step_runner.step_limit); log it.

    Yields ``tool_progress`` events while it runs, whenever it says it does
    something else (step_progress), then ``(result, status, elapsed_ms)``.

    A step still working at the limit is ``running``, not failed: the pane
    stops waiting, and the worker writes its real outcome to the log entry.
    """
    limit = step_limit(action)
    run = StepRun(action, ctx, arguments)
    worker = asyncio.ensure_future(sync_to_async(run.work, thread_sensitive=False)())
    done, shown = set(), []
    while not done and (left := run.started + limit - time.monotonic()) > 0:
        done, _pending = await asyncio.wait(
            {worker}, timeout=min(left, PROGRESS_SECONDS)
        )
        steps = run.progress.steps()
        if not done and steps != shown:
            shown = steps
            yield {
                "type": "tool_progress",
                "name": shown_title(action, language),
                "steps": steps,
            }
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
        result_text=step_detail(action, result, status),
    )
    if status == "running":
        await sync_to_async(run.gave_up)(logged)
    yield result, status, elapsed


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
    found: list[AssistantAction] | None = None,
    confirmed: tuple[AssistantAction, dict] | None = None,
    language: str | None = None,
    meter=None,
) -> AsyncIterator[dict]:
    """Stream one turn; tools only when the destination accepts them.

    ``found`` are the tools the model finds with ``find_tools`` and runs with
    ``use_tool`` (tool_search.py); None = it has only ``actions``.
    ``confirmed`` is a destructive call the user has just confirmed in the
    pane: it runs first, as the user's own step, then the model continues.
    ``language`` is the user's, for the error sentence (errors.py).
    ``meter`` (context_usage.py) adds the turn's ``context_usage`` events.
    """
    actions = actions or []
    whole = _limit(
        "SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS", DEFAULT_TURN_TIMEOUT_SECONDS
    )
    if not (entry.tools and actions and ctx is not None):
        streamed, cut = "", None
        until = time.monotonic() + whole

        def left() -> float:
            return max(0.0, until - time.monotonic())

        def answer(**sampling):
            return _streamed(
                entry, messages, language, meter, seconds=left(), **sampling
            )

        plain = SecondTry(entry, left, language).stream(answer)
        async with aclosing(plain) as events:
            async for event in events:
                if event["type"] == "chunk":
                    streamed += event["text"]
                elif event["type"] == CUT_OFF:
                    cut = cut_off_event(
                        language, visible=event["visible"], why=event["why"]
                    )
                    continue  # said last, unless the reply is taken back
                elif event["type"] == "done" and NumberSources(messages).invented(
                    streamed
                ):
                    # Already on the screen, and no tool could read anything: the
                    # reply is replaced at once, the model is not asked again.
                    cut = None
                    if ctx is not None:
                        await _check(
                            ctx, entry, INVENTED_DATA, "replaced", [INVENTED_DATA]
                        )
                    text = invented_data_line(language, can_read=False)
                    yield {"type": "replace", "text": text}
                if event["type"] == "done" and cut is not None:
                    yield cut
                yield event
        return
    reachable = [*actions, *(found or [])]
    by_name = {action.name: action for action in reachable}
    tools = [action.tool() for action in actions]
    conversation = list(messages)
    max_steps = _limit("SCITEX_HUB_ASSISTANT_MAX_STEPS", DEFAULT_MAX_STEPS)
    deadline = time.monotonic() + whole

    def left() -> float:
        return max(min(CLOSING_SECONDS, whole), deadline - time.monotonic())

    def ask(**more):
        return _round(
            entry, conversation, ctx, language, meter=meter, seconds=left(), **more
        )

    second_try = SecondTry(entry, lambda: deadline - time.monotonic(), language)
    steps = 0
    noted = False  # the results note is asked for once per turn
    # One Confirm card per turn: once the user is asked, the turn ends with text
    # (rehearsal 7: a model called publish six times in one turn).
    asked = False
    # What this turn did: the final reply is checked against it (finish_gate).
    gate = FinishGate(messages, reachable, called=confirmed is not None)
    # What the pane itself says after the answer (user_notes.py).
    notes: list[str] = unfinished.notes_of(ctx)

    def go_on():
        """The steps the message asks for (small_tools)."""
        run = partial(_run_step, ctx=ctx, entry=entry, language=language)
        return unfinished.steps(ctx, actions, run, gate, language)

    try:
        if confirmed is None and unfinished.may_go_on(ctx, actions):
            # A clear order for whole steps needs no AI: none is asked.
            async for event in go_on():
                yield event
            own = unfinished.own_words(ctx, language)
            yield {"type": "chunk", "text": user_notes.followed_by(own, notes)}
            yield {"type": "done"}
            return
        if confirmed is not None:
            action, arguments = confirmed
            label = shown_title(action, language)
            yield _start_event(label, action)
            async for event in _run_step(action, ctx, entry, arguments, language):
                if isinstance(event, tuple):
                    result, status, elapsed = event
                else:
                    yield event
            steps += 1
            gate.saw(action, result, status)
            user_notes.collect_from(notes, result)
            for event in _step_events(label, result, status, elapsed, action, ctx):
                yield event
            name, given = action.name, arguments
            if found is not None:
                name, given = tool_search.as_sent(action, arguments, actions)
            conversation += [
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "confirmed",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(given),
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
        rounds, read_limit = 0, read_cap()
        reads = Counter()  # by the reader's name
        searches = tool_search.MAX_SEARCHES if found is not None else 0
        # Rounds are bounded too: unknown or unconfirmed calls run no step;
        # skill reads get rounds of their own (skill_budget.py).
        max_rounds = max_steps + read_limit + searches
        cut_in_a_call = False  # the model may write a cut-off call once more
        while (
            steps < max_steps and rounds <= max_rounds and time.monotonic() < deadline
        ):
            rounds += 1
            async with aclosing(second_try.round(partial(ask, tools=tools))) as events:
                async for event in events:
                    if isinstance(event, tuple):
                        message = event[1]
                    else:
                        yield event
            calls = [c for c in message.get("tool_calls") or [] if isinstance(c, dict)]
            cut = message.get("cut_off")
            why = cut["why"] if cut else LIMIT
            if not calls:
                if (own := unfinished.answer(ctx)) is not None:
                    yield {"type": "chunk", "text": user_notes.followed_by(own, notes)}
                    yield {"type": "done"}
                    return
                text = message.get("content") or ""
                if cut and not text.strip():
                    # Only thinking, and there is no second try (any more).
                    for event in nothing_to_read(gate.changed, notes, language, why):
                        yield event
                    return
                unmet = gate.unmet(text)
                if unmet and why == LIMIT and gate.may_refuse(unmet):
                    # Not shown: the same model is asked once more (finish_gate).
                    await _check(ctx, entry, FINISH_GATE, "refused", unmet)
                    conversation += gate.continuation(text, unmet)
                    continue
                shown = await _shown(gate, text, unmet, ctx, entry, language)
                yield {"type": "chunk", "text": user_notes.followed_by(shown, notes)}
                if cut and not _taken_back(unmet):
                    yield cut_off_event(language, visible=True, why=why)
                yield {"type": "done"}
                return
            conversation.append(
                {
                    "role": "assistant",
                    "content": message.get("content"),
                    "tool_calls": sendable(calls),
                }
            )
            for call in calls:
                if found is not None:
                    # A call through use_tool is the real tool's from here on.
                    call = tool_search.meant(call)
                name = (call.get("function") or {}).get("name")
                action = by_name.get(name)
                label = shown_title(action, language) if action else str(name)[:64]
                schema = action.parameters if action else None
                arguments, fault = read_call(call, schema, cut=bool(cut))
                yield _start_event(label, action)
                if action is None:
                    error = tool_search.unknown(found is not None)
                    result = ActionResult({"ok": False, "error": error})
                    status, elapsed = "failed", 0
                elif fault:
                    # Never run, and never put before the user to confirm.
                    result = call_not_run(fault, bool(cut), language)
                    status, elapsed = "refused" if cut else "failed", 0
                elif name == tool_search.FIND and reads[name] >= searches:
                    result = tool_search.search_limit_result()
                    status, elapsed = "refused", 0
                elif name == SKILL_READ and reads[name] >= read_limit:
                    # Skill reads have their own cap (skill_budget.py).
                    result, status, elapsed = (
                        read_limit_result(read_limit),
                        "refused",
                        0,
                    )
                elif (
                    not is_read(action) and steps >= max_steps
                ) or time.monotonic() >= deadline:
                    result = ActionResult(
                        {"ok": False, "error": "Not run: this turn's step limit."}
                    )
                    status, elapsed = "refused", 0
                elif (blocked := refusal(action, arguments, reachable)) is not None:
                    # Not the SciTeX way: nothing runs (scitex_way.py).
                    result, status, elapsed = blocked, "refused", 0
                    await _check(ctx, entry, SCITEX_WAY_BLOCK, "refused", blocked.data["rules"], name)  # fmt: skip
                elif action.asks_first(arguments) and asked:
                    result = ActionResult(
                        {
                            "ok": False,
                            "needs_confirmation": True,
                            "error": "Already waiting for the user's Confirm in "
                            "the pane; not asked again.",
                        }
                    )
                    status, elapsed = "needs_confirmation", 0
                elif action.asks_first(arguments):
                    asked = True
                    token = await _ask_confirmation(action, ctx, entry, arguments)
                    # Its own question may read the project (AssistantAction.question).
                    texts = await sync_to_async(confirm_texts)(
                        action, label, language, arguments
                    )
                    yield {
                        "type": "confirm",
                        "token": token,
                        "name": label,
                        "app": action.app,
                        "arguments": arguments if isinstance(arguments, dict) else {},
                        **texts,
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
                    async for event in _run_step(
                        action, ctx, entry, arguments, language
                    ):
                        if isinstance(event, tuple):
                            result, status, elapsed = event
                        else:
                            yield event
                    # A skill read is not one of the turn's actions.
                    if is_read(action):
                        reads[name] += 1
                    else:
                        steps += 1
                gate.saw(action, result, status)
                user_notes.collect_from(notes, result)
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
            if unfinished.over(ctx):
                own = unfinished.answer(ctx)
                yield {"type": "chunk", "text": user_notes.followed_by(own, notes)}
                yield {"type": "done"}
                return
            if cut:
                if cut_in_a_call or why != LIMIT:
                    for event in nothing_to_read(gate.changed, notes, language, why):
                        yield event
                    return
                cut_in_a_call = True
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
        async with aclosing(second_try.round(ask)) as events:
            async for event in events:
                if isinstance(event, tuple):
                    message = event[1]
                else:
                    yield event
        text, cut = message.get("content") or "", message.get("cut_off")
        why = cut["why"] if cut else LIMIT
        if cut and not text.strip():
            for event in nothing_to_read(gate.changed, notes, language, why):
                yield event
            return
        # No tools are left to fix an unmet check: it is said (finish_gate).
        unmet = [] if asked else gate.unmet(text)
        shown = await _shown(gate, text, unmet, ctx, entry, language)
        yield {"type": "chunk", "text": user_notes.followed_by(shown, notes)}
        if cut and not _taken_back(unmet):
            yield cut_off_event(language, visible=True, why=why)
        yield {"type": "done"}
    except transport.TransportError as exc:
        done = unfinished.after_failure(ctx, gate, language)
        if done is not None:
            # First what was made; the pane keeps it beside the error.
            yield {"type": "chunk", "text": user_notes.followed_by(done, notes)}
        yield error_event(exc, language)


def _taken_back(unmet: list) -> bool:
    """Whether another text stands in place of the reply (:func:`_shown`)."""
    return bool({NO_TOOL_CLAIM, INVENTED_DATA, UNCHECKED_NUMBER}.intersection(unmet))


async def _shown(gate, text: str, unmet: list, ctx, entry, language) -> str:
    """The reply as shown: as is, or with the honest lines of its unmet checks.

    A step line in it is the model's invention; the pane shows the real steps.
    """
    text = without_step_lines(text) or text
    if not unmet:
        return text
    if NO_TOOL_CLAIM in unmet:
        # Replaced, not followed: a copied count would still read as this
        # turn's result (reply_check.py).
        await _check(ctx, entry, NO_TOOL_CLAIM, "replaced", unmet)
    if INVENTED_DATA in unmet:
        await _check(ctx, entry, INVENTED_DATA, "replaced", unmet)
    await _check(ctx, entry, FINISH_GATE, "unmet", unmet)
    return gate.shown(text, unmet, language)


# EOF
