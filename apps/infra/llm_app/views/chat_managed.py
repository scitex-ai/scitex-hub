"""The managed assistant's turn: messages, page/project context, confirmations.

Split out of views/chat.py (size); chat.py re-exports every name here.
"""

from contextlib import aclosing

from asgiref.sync import sync_to_async
from django.http import JsonResponse
from django.utils import translation

from apps.infra.llm_app.assistant import destinations
from apps.infra.llm_app.assistant.page_state import split_state, without_old_answers
from apps.infra.llm_app.assistant.user_clock import clock_line
from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    resolve_project,
    toolset_for,
)
from apps.infra.llm_app.assistant.availability import model_note, unavailable_event
from apps.infra.llm_app.assistant.chat_only import chat_only
from apps.infra.llm_app.assistant.container_operations import figure_tools_note
from apps.infra.llm_app.assistant.context_usage import turn_meter
from apps.infra.llm_app.assistant.earlier_steps import earlier_steps_note
from apps.infra.llm_app.assistant.history_clearance import (
    WITHHELD_NOTE,
    allowed_history,
)
from apps.infra.llm_app.assistant.serving import Serving, serving_events
from apps.infra.llm_app.assistant.skill_budget import small_budget
from apps.infra.llm_app.assistant.small_tools import kept_back, setup, unfinished
from apps.infra.llm_app.assistant.skill_reader import offered_reader, reader_namespaces
from apps.infra.llm_app.assistant import tool_search
from apps.infra.llm_app.assistant.tool_budget import fit_toolset
from apps.infra.llm_app.assistant.context_text import context_text_event
from apps.infra.llm_app.assistant.turn import (
    actions_prompt,
    assistant_events,
    identity_line,
    model_switch_note,
)
from apps.infra.llm_app.views.chat_prompt import (
    _build_system_prompt,
    _history_messages,
    _inject_project_root,
    history_left_out,
    is_guide,
    request_context,
)
from apps.infra.llm_app.views.sse_utils import build_multimodal_user_msg


async def _chat_messages(
    data: dict,
    user,
    *,
    can_act: bool,
    entry=None,
    actions=(),
    unavailable=(),
    figures: str = "",
    facts: dict | None = None,
    earlier: str = "",
    small_text: str = "",
    more: str = "",
) -> list[dict]:
    """System text, the prior turns, then the new message; the size is logged.

    On a managed destination (``entry``) the text starts with who the
    assistant is (that destination) and ends with the app actions it may run,
    what it has for figures (``figures``, ``container_operations.
    figure_tools_note``), then the ones it may not run now and why
    (``unavailable``). *facts*, when given, is told how many older turns did
    not fit (``history_left_out``). *earlier* names the steps of the turns before
    (``earlier_steps_note``). *small_text* is the whole system text of an AI with
    a small limit (``small_tools.setup``), *more* the line about the tools a large
    one can look for (``tool_search``).
    """
    from apps.infra.llm_app.page_context import log_system_text

    context = request_context(data)
    # The user chose chat only: the text says so, whatever the destination.
    can_act = (can_act or bool(actions)) and not await sync_to_async(chat_only)(user)
    # Off the event loop: an app's page context may read the database.
    system_prompt = await sync_to_async(_build_system_prompt)(
        context,
        user,
        can_act=can_act,
        # The answer follows the user's interface language; the app's own
        # steps (the tools) replace the page's declared actions in the guide.
        language=translation.get_language(),
        # The Hub's own operations sit beside every page's: only the page
        # app's own steps replace the page's declared actions.
        tools_listed=entry is not None
        and any(a.operation and a.package != "hub" for a in actions),
        # The index of the skills the offered skill_read reads.
        skill_namespaces=reader_namespaces(actions),
        # A small budget (Groq's 8,000 TPM): the compact index.
        skill_compact=small_budget(entry),
        **({"clearance": entry.clearance} if entry is not None else {}),
    )
    if can_act and not small_text:
        system_prompt = await _inject_project_root(
            system_prompt, user, context.get("project_slug", "")
        )
    if entry is not None:
        system_prompt = "\n\n".join(
            part
            for part in (
                identity_line(entry),
                system_prompt,
                actions_prompt(actions, more),
                figures,
                model_note(list(unavailable)),
            )
            if part
        )
    system_prompt = small_text or system_prompt
    # The page's present state stands after the conversation, not before it.
    system_prompt, state = split_state(system_prompt)
    log_system_text(system_prompt, mode="guide" if is_guide(context) else "full")
    # Only what was exchanged with an AI cleared for no more than this one.
    entries = await sync_to_async(destinations.catalog)(user) if entry else []
    shown = kept_back.for_history(data.get("history"), entry)
    history, withheld = allowed_history(shown, entry, entries)
    if state:
        history = without_old_answers(history, data.get("prompt", ""))
    # The user switched the AI model mid-conversation: the new model is told so
    # once, before the new message.
    switched = (
        [{"role": "system", "content": model_switch_note(entry)}]
        if entry is not None and data.get("model_switched") is True
        else []
    )
    if withheld:
        switched = [*switched, {"role": "system", "content": WITHHELD_NOTE}]
    if earlier:
        switched = [*switched, {"role": "system", "content": earlier}]
    # After the history, so that the text before it stays the same every minute.
    if clock := clock_line(data.get("time_zone")):
        switched = [*switched, {"role": "system", "content": clock}]
    # Trimmed (oldest first) to the budget of the destination serving
    # this turn: a smaller model trims, a larger one gets everything.
    kept = _history_messages(
        history,
        budget_tokens=entry.history_budget() if entry is not None else None,
    )
    if facts is not None:
        facts["history_left_out"] = history_left_out(history, kept)
    return [
        {"role": "system", "content": system_prompt},
        *kept,
        *switched,
        *state,
        build_multimodal_user_msg(
            data.get("prompt", "").strip(), data.get("attachments", [])
        ),
    ]


def _action_context(request, context: dict) -> ActionContext:
    """The asking user, their selected project (owned only) and the page."""
    from urllib.parse import parse_qs, urlsplit

    page = context.get("ctx_path") or context.get("page") or ""
    page = page if isinstance(page, str) else ""
    ref = context.get("project_slug")
    if not ref and page:
        ref = (parse_qs(urlsplit(page).query).get("project") or [""])[0]
    ref = ref if isinstance(ref, str) else ""
    project = resolve_project(request.user, ref) if ref else None
    return ActionContext(
        request=request,
        user=request.user,
        project=project,
        page=page,
        requested_project=ref,
    )


#: How long a destructive call waits for the user's Confirm in the pane.
CONFIRM_WINDOW_SECONDS = 600


def _confirmed_call(ctx: ActionContext, token: object, actions: list):
    """The destructive call this user confirms with ``token``; runs at most once.

    Only a call stored for the same user and project within the window, whose
    action is still offered on this page, is returned.
    """
    from datetime import timedelta

    from django.utils import timezone

    from apps.infra.llm_app.models import AssistantStep

    if not isinstance(token, str) or not 16 <= len(token) <= 64:
        return None
    step = AssistantStep.objects.filter(
        user=ctx.user,
        confirm_token=token,
        status="needs_confirmation",
        project_ref=ctx.project_ref,
        created_at__gte=timezone.now() - timedelta(seconds=CONFIRM_WINDOW_SECONDS),
    ).first()
    action = next((a for a in actions if step and a.name == step.name), None)
    if action is None:
        return None
    claimed = AssistantStep.objects.filter(
        pk=step.pk, status="needs_confirmation"
    ).update(status="confirmed")
    return (action, step.arguments) if claimed else None


async def _managed_turn(request, data: dict, entry):
    """Messages and events of one managed-assistant turn (actions included).

    While *entry*'s endpoint is down the turn waits for it ("switching" line)
    through a short gap; past it the turn ends with one error line saying the
    model is unavailable and another can be picked in the pane. No other
    model is ever called in its place.
    """
    return _turn_events(request, data, entry)


async def _turn_events(request, data: dict, entry):
    refusal, chosen = None, entry
    async for item in serving_events(entry, translation.get_language()):
        if isinstance(item, Serving):
            entry, refusal = item.entry, item.refusal
        else:
            yield item
    ctx = await sync_to_async(_action_context)(request, request_context(data))
    if entry is None and not setup.is_small(chosen, ctx.page):
        # The chosen model is down: an honest failure, nothing sent out.
        yield refusal
        return
    down, entry = entry is None, chosen
    # The chosen entry's own clearance.
    ctx.clearance, ctx.destination = entry.clearance, entry.label
    # A long read comes in parts the size this model reads (skill_reader).
    ctx.result_budget = entry.result_budget()
    ctx.context_tokens = entry.context_tokens
    figures, more, found = "", "", None
    only_chat = await sync_to_async(chat_only)(request.user)
    small = not only_chat and setup.is_small(entry, ctx.page)
    if not only_chat:
        # The files of this message go into the project; what a small AI is
        # asked for is read from the words (small_tools).
        with translation.override(translation.get_language()):
            prepared = await sync_to_async(setup.prepare)(
                ctx,
                str(data.get("prompt") or ""),
                small=small,
                time_zone=data.get("time_zone"),
            )
        if prepared.answer:
            yield {"type": "chunk", "text": prepared.answer}
            yield {"type": "done"}
            return
        data = {**data, "prompt": prepared.prompt}
    begins = not data.get("history")  # the first question of a conversation
    if small:
        data["history"] = setup.recent(data.get("history"))
    small_text = ""
    if down and only_chat:
        yield refusal
        return
    if only_chat:
        # The user chose chat only: nothing is offered, and nothing is
        # reported missing (the user knows why).
        usable, actions, unavailable = [], [], ()
    else:
        # Every tool a gate leaves out is reported to the model and the user.
        usable, unavailable = await sync_to_async(toolset_for)(ctx, tools=entry.tools)
        searches = not small and tool_search.is_on(entry)
        if searches:
            # The same few tools in every request, and a search for the others.
            offer = await sync_to_async(tool_search.offer)(
                ctx, usable, translation.get_language()
            )
            actions, found = offer.sent, offer.found
            more = await sync_to_async(tool_search.more_line)(found)
        else:
            # The page's own, then the container tools most relevant to the
            # message, within the entry's budget.
            actions = await sync_to_async(fit_toolset)(
                ctx, entry, usable, str(data.get("prompt") or "")
            )
        if small:
            # Its few whole steps instead, and no list of what is missing.
            actions, unavailable = await sync_to_async(setup.toolbox)(
                ctx, usable, translation.get_language()
            ), ()
            small_text = await sync_to_async(setup.system_text)(
                ctx,
                entry.label,
                request_context(data),
                language=translation.get_language(),
                # Told of tools it does not have, a model calls one, and its
                # provider refuses the whole answer.
                tools=bool(actions),
            )
        if down and not unfinished.may_go_on(ctx, actions):
            yield refusal  # only a whole step runs without the model
            return
        # The skill reader reads FigRecipe's skill only beside figure tools sent.
        if not searches:
            actions = await sync_to_async(offered_reader)(ctx, actions)
        # Figures are asked for on any page: the model is told what it has.
        if not small:
            figures = await sync_to_async(figure_tools_note)(
                ctx, usable if searches else actions, searched=searches
            )
    confirmed = None
    if actions and data.get("confirm_token"):
        # Any usable action: the confirmed call need not rank this message.
        confirmed = await sync_to_async(_confirmed_call)(
            ctx, data.get("confirm_token"), usable
        )
        if found is None and confirmed is not None and confirmed[0] not in actions:
            # The call the conversation now holds names a tool it defines.
            actions = [*actions, confirmed[0]]
    facts: dict = {}
    # Which files the last figures and texts came from.
    earlier = await sync_to_async(
        lambda: earlier_steps_note(
            request.user,
            ctx.project_ref,
            entry,
            destinations.catalog(request.user),
            data.get("history"),
        )
    )()
    messages = await _chat_messages(
        data,
        request.user,
        can_act=False,
        entry=entry,
        actions=actions,
        unavailable=unavailable,
        figures=figures,
        facts=facts,
        earlier="" if small else earlier,
        small_text=small_text,
        more=more,
    )
    # How much context the turn uses, shown in the pane.
    meter = await sync_to_async(turn_meter)(
        entry,
        request_context(data),
        messages,
        actions,
        available=len(usable),
        history_left_out=facts.get("history_left_out", 0),
    )
    if small and not request.user.is_staff:
        meter = None  # tokens say nothing to a person who asks for a figure
    events = assistant_events(
        entry,
        messages,
        ctx=ctx,
        actions=actions,
        found=found,
        confirmed=confirmed,
        language=translation.get_language(),
        meter=meter,
    )
    # The text the AI gets, for the user to read (context_text.py); not stored.
    given = context_text_event(messages, actions)
    if small and not request.user.is_staff:
        given = None  # shown with the meter, which a small AI does not show
    if given is not None:
        events = _prefixed(given, events)
    notice = await sync_to_async(unavailable_event)(
        unavailable, model=entry.label, language=translation.get_language()
    )
    if notice is not None:
        events = _prefixed(notice, events)
    async with aclosing(events):
        async for event in events:
            if small and event["type"] == "done":
                if hint := setup.lines_under(prepared.turn, begins=begins):
                    yield {"type": "hint", "text": hint}
            yield event


async def _prefixed(event: dict, events):
    """*event* (the ``unavailable`` note), then *events*."""
    async with aclosing(events):
        yield event
        async for item in events:
            yield item


async def _managed_answer(request, data: dict, entry) -> JsonResponse:
    """The non-streamed managed turn: the text, the actions run, pages opened."""
    chunks, tools_used, opened, steps, confirmations = [], [], [], [], []
    unavailable = cut_off = None
    async for event in await _managed_turn(request, data, entry):
        if event["type"] == "error":
            body = {k: v for k, v in event.items() if k != "type"}
            status = 429 if event.get("category") == "rate_limited" else 502
            return JsonResponse({"success": False, **body}, status=status)
        if event["type"] == "chunk":
            chunks.append(event["text"])
        elif event["type"] == "replace":
            chunks = [event["text"]]
        elif event["type"] == "tool_start":
            tools_used.append(event["name"])
        elif event["type"] == "tool_end":
            steps.append({k: v for k, v in event.items() if k != "type"})
        elif event["type"] == "confirm":
            confirmations.append({k: v for k, v in event.items() if k != "type"})
        elif event["type"] == "open":
            opened.append({"url": event["url"], "label": event["label"]})
        elif event["type"] == "unavailable":
            unavailable = {k: v for k, v in event.items() if k != "type"}
        elif event["type"] == "cut_off":
            cut_off = {k: v for k, v in event.items() if k != "type"}
    return JsonResponse(
        {
            "success": True,
            "text": "".join(chunks),
            "tools_used": tools_used,
            "steps": steps,
            "confirmations": confirmations,
            "opened": opened,
            "unavailable": unavailable,
            "cut_off": cut_off,
        }
    )


# EOF
