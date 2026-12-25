"""What a chat request sends to the model: system text, prior turns, the message.

The agent panel (a ``ctx_path`` in the request context) gets the short page
guide of ``page_context.guide_prompt``; an app that provides its own text
gets it (``assistant.app_prompt``); every other chat the full prompt with skills and tool groups. The
SciTeX skills index follows any of them (``assistant.skill_reader``). The
views in ``chat.py`` / ``chat_managed.py`` assemble the list.
"""

from apps.infra.llm_app.assistant.reply_check import without_step_lines

#: Prior turns of the conversation sent back with a new message (agent panel).
MAX_HISTORY_MESSAGES = 6
MAX_HISTORY_CHARS_EACH = 1_500


#: Upper bounds on what a managed destination's history may hold before its
#: token budget is applied (the browser sends at most this much).
MAX_BUDGETED_MESSAGES = 200
MAX_BUDGETED_CHARS_EACH = 8_000


def estimate_tokens(text: str) -> int:
    """A conservative token count: about one per Japanese character, one per
    three bytes of ASCII (no tokenizer for every provider's model)."""
    return -(-len(text.encode("utf-8")) // 3)


#: Between the start and the end of an answer that is longer than its share.
LEFT_OUT = "\n[…]\n"


def _both_ends(text: str, each: int) -> str:
    """*text* in at most *each* characters, its start and its end: the newest
    answer may have ended at the output limit, and "continue" goes on from there
    (embed-conversation.ts does the same)."""
    if len(text) <= each:
        return text
    half = (each - len(LEFT_OUT)) // 2
    return text[:half] + LEFT_OUT + text[-half:]


#: Stands after a question that got no answer (the AI service failed, or the
#: user stopped it), so the model does not take it for the one to answer now.
UNANSWERED_NOTE = (
    "(That message got no answer: the AI service failed or was stopped. "
    "I will not act on it unless you ask again.)"
)


def _mark_unanswered(turns: list[dict]) -> list[dict]:
    """*turns* with :data:`UNANSWERED_NOTE` after each question left open."""
    marked = []
    for position, turn in enumerate(turns, start=1):
        marked.append(turn)
        following = turns[position : position + 1]
        if turn["role"] == "user" and not (
            following and following[0]["role"] == "assistant"
        ):
            marked.append({"role": "assistant", "content": UNANSWERED_NOTE})
    return marked


def _history_messages(raw, *, budget_tokens: int | None = None) -> list[dict]:
    """The user/assistant turns the browser sent, as chat messages.

    Only plain text of the two conversational roles is kept. Without a budget,
    the last few turns, each cut to a bounded length. With *budget_tokens* (a
    managed destination's history budget), the newest turns that fit in it:
    a large-context model gets the whole conversation, a small one its tail.
    A question that got no answer is marked as such.
    """
    if not isinstance(raw, list):
        return []
    budgeted = budget_tokens is not None
    count = MAX_BUDGETED_MESSAGES if budgeted else MAX_HISTORY_MESSAGES
    each = MAX_BUDGETED_CHARS_EACH if budgeted else MAX_HISTORY_CHARS_EACH
    turns = []
    newest = raw[-1] if raw else None
    for item in raw[-count:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        text = str(item.get("text") or "").strip()
        if role == "assistant":
            text = without_step_lines(text)  # the pane's words, not the AI's
        last_answer = role == "assistant" and item is newest
        text = _both_ends(text, each) if last_answer else text[:each]
        if role in ("user", "assistant") and text:
            turns.append({"role": role, "content": text})
    if not budgeted:
        return _mark_unanswered(turns)
    kept, used = [], 0
    for turn in reversed(turns):
        used += estimate_tokens(turn["content"])
        if used > budget_tokens:
            break
        kept.append(turn)
    return _mark_unanswered(kept[::-1])


def history_left_out(raw, kept: list[dict]) -> int:
    """How many turns of *raw* are not among the *kept* ones (the oldest ones).

    Said in the pane: a conversation that outgrew the model must not just
    seem forgetful.
    """
    turns = [
        item
        for item in (raw if isinstance(raw, list) else [])
        if isinstance(item, dict)
        and item.get("role") in ("user", "assistant")
        and str(item.get("text") or "").strip()
    ]
    # The note after an unanswered question is ours, not a turn.
    own = sum(turn["content"] == UNANSWERED_NOTE for turn in kept)
    return max(0, len(turns) - (len(kept) - own))


def _build_system_prompt(
    context: dict,
    user,
    sync_to_async=None,
    *,
    can_act: bool = True,
    language: str | None = None,
    tools_listed: bool = False,
    skill_namespaces: list[str] | None = None,
    skill_compact: bool = False,
    clearance: str | None = None,
) -> str:
    """Build system prompt with skill-aware context injection.

    The agent panel gets the page guide and nothing else: no skill text, no
    tool names, no paths. Every other chat uses the rich base prompt from
    export_chat_prompt() which includes web app structure, all skills, key
    patterns, and MCP tool groups — matching the depth that terminal agents
    receive via SKILL.md. *skill_namespaces* are those of the ``skill_read``
    tool offered this turn (``assistant.skill_reader``); *skill_compact* asks
    for the compact index (``assistant.skill_budget.small_budget``). *clearance*
    is that of the AI the text goes to (``None``: the lowest): an app leaves out
    what it may not get.
    """
    from apps.infra.llm_app.assistant.app_prompt import (
        join_texts,
        provider_prompt,
        skill_text,
    )
    from apps.infra.llm_app.page_context import guide_prompt

    # The SciTeX skills index (scitex_dev skills), after whichever text the
    # page gets; the model reads the pages with skill_read.
    skill = skill_text(context, namespaces=skill_namespaces, compact=skill_compact)

    # An app that provides its own assistant text (manifest
    # "assistant_prompt") gets it instead of the generic guide (sync: the
    # provider may read the DB and project files).
    own = provider_prompt(
        context, user, language=language, can_act=can_act, clearance=clearance
    )
    if own:
        return join_texts(own, skill)

    guide = guide_prompt(
        context, can_act=can_act, language=language, tools_listed=tools_listed
    )
    if guide:
        return join_texts(guide, skill)

    from apps.infra.llm_app.skills import build_system_prompt, get_skill_for_page
    from apps.infra.llm_app.skills.export import export_chat_prompt

    base_prompt = export_chat_prompt()

    if can_act:
        # Project file guidance; the tool list is auto-discovered from MCP.
        base_prompt += (
            "When working with project files use the project_* tools. "
            "Always pass the exact root_path shown in this prompt.\n"
        )
    else:
        # No tools this turn (chat only, or a destination without tools).
        from apps.infra.llm_app.page_context import NO_ACT_RULE

        base_prompt += NO_ACT_RULE + "\n"

    if context.get("project"):
        base_prompt += f"\nCurrent project: {context['project']}"
    if context.get("current_file"):
        base_prompt += f"\nUser is viewing: {context['current_file']}"

    # Skill-aware enhancement (active skill for current page)
    page = context.get("page", "")
    page_skill = get_skill_for_page(page) if page else None
    page_hints = context.get("page_hints", [])

    return join_texts(
        build_system_prompt(page_skill, base_prompt, page_hints or None), skill
    )


def _owned_project_slug(project_ref: object, username: str) -> str:
    """Accept a bare slug or the signed-in user's owner/slug link."""
    if not isinstance(project_ref, str):
        return ""
    owner, separator, slug = project_ref.partition("/")
    if not separator:
        return owner
    if owner != username or "/" in slug:
        return ""
    return slug


async def _inject_project_root(prompt: str, user, project_ref: str) -> str:
    """Resolve project root path server-side and append to system prompt."""
    from asgiref.sync import sync_to_async

    project_slug = _owned_project_slug(project_ref, user.username)
    if not project_slug:
        return prompt
    try:
        from apps.infra.project_app.models import Project
        from apps.infra.project_app.services.agent_environment import run_note
        from apps.infra.project_app.services.filesystem.paths import (
            get_project_root_path,
        )

        project = await sync_to_async(
            lambda: Project.objects.filter(owner=user, slug=project_slug).first()
        )()
        if project:
            root = await sync_to_async(get_project_root_path)(user, project)
            if root:
                prompt += (
                    f"\nProject root path: {root}"
                    "\nUse this exact root_path when calling project_* file tools."
                )
                # The one sentence on the image its SciTeX tools run on (and,
                # for a fallback, the one it was made with).
                ran_on = await sync_to_async(run_note)(root, username=user.username)
                if ran_on:
                    prompt += f"\n{ran_on}"
    except Exception:
        pass  # project context is optional
    return prompt


def _derive_app_name(context: dict) -> str:
    """Derive app_name from page context for accurate usage tracking."""
    from django.conf import settings

    from apps.infra.llm_app.skills import get_skill_for_page

    page = context.get("page", "") or context.get("ctx_path", "")
    if isinstance(page, str) and page:
        segments = page.partition("?")[0].split("/", 3)
        if len(segments) >= 3 and segments[:2] == ["", "apps"]:
            if segments[2] in settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES:
                return segments[2]
        skill = get_skill_for_page(page)
        if skill:
            return f"{skill.app_name}_app"
    return "llm_app"


def request_context(data: dict) -> dict:
    """The request's page context; anything that is not a mapping is none."""
    context = data.get("context", {})
    return context if isinstance(context, dict) else {}


def is_guide(context: dict) -> bool:
    """True for the agent panel, whose system text is the short page guide."""
    path = context.get("ctx_path")
    return isinstance(path, str) and path.startswith("/")


# EOF
