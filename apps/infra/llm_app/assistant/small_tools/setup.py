"""One question to an AI with a small limit: its project, tools and system text.

"Small" is an AI without a configured context or result size: the deployment
then runs it on the budgets made for a provider's limit per minute (Groq's free
plan: 8,000 tokens for request and reply together). On an app page that brings
its own steps the app's assistant stays as it is.
"""

from __future__ import annotations

import dataclasses
import logging
from functools import partial

from django.core.cache import cache
from django.utils import translation
from django.utils.translation import gettext as _

from apps.infra.hub_api.tool_facts import Facts

from . import clip, paper, shown_names, undo
from .request import (
    BACK,
    COMPARE,
    NAMES,
    ORIGIN,
    PDF,
    WRITE,
    SmallTurn,
    asks_to_do,
    asks_to_remove,
    reads_a_text,
    tables_in,
)
from .step_base import project_root_of
from .tools import ACTIONS, with_names

logger = logging.getLogger(__name__)


#: Beside the four steps: other tools whose words fit the message, and what
#: their definitions may cost (``tool_budget.definition_tokens``, bytes / 3).
MAX_OTHER_TOOLS = 4
OTHER_TOOL_TOKENS = 1_200
#: Estimated tokens of earlier conversation sent to a small AI.
HISTORY_TOKENS = 600
#: The project of the person's last question, for a page that names none.
_LAST = "assistant:last-project:{}"
LAST_SECONDS = 12 * 3600


def is_on() -> bool:
    """``SCITEX_HUB_ASSISTANT_SMALL_TOOLS`` (default on)."""
    from django.conf import settings

    return bool(getattr(settings, "SCITEX_HUB_ASSISTANT_SMALL_TOOLS", True))


def is_small(entry, page: str = "") -> bool:
    """Whether *entry* gets the small toolbox on *page*."""
    from django.conf import settings

    from ..app_operations import page_package
    from ..skill_budget import small_budget

    if not is_on() or entry is None or not entry.tools or not small_budget(entry):
        return False
    return page_package(page) not in settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES


# ------------------------------------------------------------------ project


def _own_projects(user) -> list:
    from apps.infra.project_app.models import Project

    found = Project.objects.filter(owner=user, project_type="local")
    return [p for p in found.order_by("-updated_at")[:50] if not p.is_home]


def _new_project(user):
    """A private project for a person who has none; None when it cannot be made."""
    from scitex_sdk.host import StorageRefused

    from apps.infra.hub_api._projects import _creation_gate
    from apps.infra.project_app.models import Project
    from apps.infra.project_app.services.project_from_template import (
        CreationFailed,
        create_from_template,
    )

    name = "my-first-study"
    try:
        _creation_gate(user)
        return create_from_template(
            user,
            name=name,
            slug=Project.generate_unique_slug(name, owner=user),
            with_samples=False,
        )
    except (StorageRefused, CreationFailed):
        logger.exception("no first project for user %s", user.pk)
        return None


def project_for(user, message: str) -> tuple[object, str]:
    """The project of a question asked where none is open: ``(project, note)``.

    The last one used here, the only one there is, the one the message names,
    or a new one for a person without any. Several to choose from: None, and
    the note asks which.
    """
    own = _own_projects(user)
    last = cache.get(_LAST.format(user.pk))
    named = [p for p in own if p.name in message or p.slug in message]
    for some in (named, [p for p in own if p.pk == last], own):
        if len(some) == 1:
            return some[0], ""
    if own:
        names = _(", ").join(p.name for p in own[:8])
        return None, _(
            "In which project should I do this? Send your question again with "
            "its name: %(names)s."
        ) % {"names": names}
    made = _new_project(user)
    if made is None:
        return None, _(
            "I could not make a project for your files. Please try again in a moment."
        )
    return made, _(
        "I made a private project for you: [%(name)s](%(link)s). Your files are there."
    ) % {"name": made.name, "link": f"/{user.username}/{made.slug}/"}


def _last_project(user):
    """The project of the person's last question, for a page that names none."""
    last = cache.get(_LAST.format(user.pk))
    return next((p for p in _own_projects(user) if p.pk == last), None)


# -------------------------------------------------------------------- turn


def _read_wish(ctx, turn: SmallTurn) -> None:
    """What the message says about names and the paper's language, as a step.

    A language counts where a paragraph stands or one is asked for: 「日本語で」
    alone is about the chat.
    """
    root, text = project_root_of(ctx), turn.message
    if root is None or not text or not _may_edit(ctx):
        return
    if reads_a_text(text) and "段落" not in text:
        return
    wish = shown_names.read(text, shown_names.known(root))
    made = paper.comparisons(root)[:1]
    stands = bool(made) and paper.stands(root, made[0]["name"])
    if stands or WRITE in turn.kinds:
        wish.language = shown_names.language_in(text)
    # A language beside "write it" is taken by that step.
    if wish.names or wish.refused or (wish.language and WRITE not in turn.kinds):
        turn.wish, turn.kinds = wish, [NAMES, *turn.kinds]
    elif set(turn.kinds) <= {WRITE} and undo.asked_for(text) and not _names_it(text):
        if undo.kept(root) is not None:
            turn.kinds = [BACK]


def _names_it(text: str) -> bool:
    """「論文からその段落を取り消して」 says what to take out: a removal, no undo."""
    return asks_to_remove(text) and any(w in text for w in ("段落", "論文", "paragraph"))


@dataclasses.dataclass
class Prepared:
    """The question as the small AI gets it, or the answer that ends the turn."""

    prompt: str
    turn: SmallTurn
    answer: str = ""


def prepare(ctx, prompt: str, *, small: bool) -> Prepared:
    """Put the message's files into the project, and read what is asked (sync).

    Files are put into the project for every AI; the rest is for a small one.
    ``ctx.project`` is filled in when the page names none.
    """
    text, given = clip.split(prompt)
    turn = SmallTurn.of(text)
    note = ""
    wanted = bool(given) or (small and turn.kinds)
    if wanted and ctx.project is None and not ctx.requested_project:
        ctx.project, note = project_for(ctx.user, text)
        if ctx.project is None:
            return Prepared(prompt, turn, answer=note)
    try:
        prompt, turn.attached = clip.adopt(ctx.user, ctx.project, prompt)
    except Exception:  # noqa: BLE001 - said to the person, the log has the rest
        logger.exception("attached files not put into the project")
        return Prepared(
            prompt,
            turn,
            answer=_(
                "Your file could not be put into the project, so I have not "
                "started. Please add it again."
            ),
        )
    if note:
        turn.note = note
    if ctx.project is not None:
        cache.set(_LAST.format(ctx.user.pk), ctx.project.pk, LAST_SECONDS)
    if small:
        ctx.small = turn
        if ctx.project is None and not ctx.requested_project:
            ctx.project = _last_project(ctx.user)
        if ctx.project is not None:
            _read_wish(ctx, turn)
    else:
        ctx.asked = turn
    return Prepared(prompt, turn)


def _spoken(run, language, ctx, arguments):
    """Run a step in the person's language: its answer is written in it."""
    with translation.override(language):
        return run(ctx, arguments)


def _said_in(language: str | None, action):
    """*action* with its title and its answer in the person's language."""
    language = language or translation.get_language()
    with translation.override(language):
        title = _(action.title)
    return dataclasses.replace(
        action, run=partial(_spoken, action.run, language), title=title
    )


#: What the whole steps are about, in the words of ``hub_api.tool_facts``.
_FACTS = {
    NAMES: Facts(
        ("paper", "figure"), ("table",), ("paper", "figure"), "project", "compute", True
    ),
    COMPARE: Facts(
        ("statistic", "figure"),
        ("table",),
        ("statistic", "figure", "claim"),
        "project",
        "compute",
        True,
    ),
    WRITE: Facts(("paper",), ("claim",), ("paper",), "project", "free", True),
    BACK: Facts(("paper",), ("paper",), ("paper",), "project", "free", True),
    PDF: Facts(("paper",), ("paper",), ("paper",), "project", "compute", True),
    ORIGIN: Facts(("claim",), ("claim",)),
}


def whole_steps(ctx, language: str | None) -> list:
    """The four steps for an AI that chooses its tools itself (``tool_search``),
    the same in every message; [] where the person may not edit the project."""
    if ctx.project is None or not _may_edit(ctx):
        return []
    return [
        dataclasses.replace(_said_in(language, action), facts=_FACTS[kind])
        for kind, action in ACTIONS.items()
    ]


def toolbox(ctx, usable: list, language: str | None) -> list:
    """The tools a small AI is offered for this message.

    The steps the message asks for; when it asks for none of them, all four and
    the few other tools whose words fit it best.
    """
    from ..tool_budget import definition_tokens, relevance, words

    turn = ctx.small
    if ctx.project is None or not _may_edit(ctx):
        return _others(usable, turn.message, relevance, words, definition_tokens)
    kinds = turn.kinds or list(ACTIONS)
    ours = [_said_in(language, with_names(ACTIONS[kind], ctx)) for kind in kinds]
    if turn.kinds:
        return ours
    return ours + _others(usable, turn.message, relevance, words, definition_tokens)


def _may_edit(ctx) -> bool:
    may = getattr(ctx.project, "can_edit", None)
    return callable(may) and bool(may(ctx.user))


def _others(usable, message, relevance, words, cost) -> list:
    asked = words(message)
    ranked = [(relevance(a, asked, set()), a) for a in usable]
    ranked = sorted((r for r in ranked if r[0] > 0), key=lambda r: -r[0])
    chosen, used = [], 0
    for _score, action in ranked:
        tokens = cost(action)
        if len(chosen) < MAX_OTHER_TOOLS and used + tokens <= OTHER_TOOL_TOKENS:
            chosen.append(action)
            used += tokens
    return chosen


def recent(history) -> list:
    """The end of the conversation, as much as a small AI gets."""
    from apps.infra.llm_app.views.chat_prompt import estimate_tokens

    if not isinstance(history, list):
        return []
    kept, left = [], HISTORY_TOKENS
    for item in reversed(history):
        text = str(item.get("text") or "") if isinstance(item, dict) else ""
        left -= estimate_tokens(text)
        if left < 0:
            break
        kept.append(item)
    return kept[::-1]


def next_step(ctx, actions: list):
    """The next step the message clearly orders and that has not run, or None.

    The steps find the table, the columns and the number themselves, in the
    project and in the person's words, so nothing is guessed. A message that only
    asks about these things (「論文の書き方を教えて」) orders none.
    """
    turn = getattr(ctx, "small", None)
    if turn is None:
        return None
    # 「control は通常睡眠」 and 「やっぱりいる」 are clear without a verb.
    clear = (NAMES, BACK)
    rest = [kind for kind in turn.kinds if kind not in clear]
    ordered = rest == [ORIGIN] or asks_to_do(turn.message)
    for kind in turn.kinds if ordered else [k for k in turn.kinds if k in clear]:
        action = next((a for a in actions if a.name == ACTIONS[kind].name), None)
        if kind not in turn.done and action is not None:
            return action
    return None


# --------------------------------------------------------------- the texts


def system_text(
    ctx,
    label: str,
    context: dict,
    *,
    language: str | None,
    tools: bool = True,
    free: tuple[int, int] | None = None,
) -> str:
    """The whole system text of a small AI (about 350 tokens)."""
    from apps.infra.llm_app.page_context import (
        _clean,
        guide_parts,
        language_line,
        page_controls,
    )

    page = guide_parts(_clean(context.get("ctx_path"), 200) or "/")[0]
    lines = [
        f"You are SciTeX Cloud Agent, a research assistant. You run on {label}.",
        language_line(language),
        f"The user is on the page: {page}." if page else "",
    ]
    if ctx.project is not None:
        lines += [f"Open project: {ctx.project.name}.", _there(ctx)]
    lines += [
        "Your tools do whole steps: compare the groups of a table (with the "
        "figure), write the results into the paper, use the user's own names and "
        "language in both, make the PDF, look up where a "
        "number comes from. When the user asks for one, call its tool at once; "
        "leave out what he did not say. The server then writes the answer."
        if tools
        else "You have no tools in this chat: call none. The server does these by "
        "itself when the user sends such a sentence: 「この表をグループで比べて」, "
        "「結果を論文に書いて」, 「段落を日本語にして」, 「列名は新しい名前にして」, "
        "「PDFで見せて」, 「この12.3はどこから来た数字？」. If he "
        "wants one of them, tell him the sentence to send.",
        "Never calculate or estimate numbers yourself, and never say that you did, "
        "checked or saved something without a tool result of this answer.",
        "If you cannot do what is asked, say so in one sentence and name one thing "
        "the user can do next.",
        "Write short plain sentences for a person who does not program. Do not "
        "name tools, programs, tokens or levels.",
        "Files are added with the paper clip under the message box.",
    ]
    controls = page_controls(context)
    names = ", ".join(f"「{c}」" for c in controls[:12])
    lines.append(
        f"The only buttons you may name: the paper clip, {names}."
        if names
        else "Name no other button."
    )
    lines.append(allowance_line(free))
    return "\n".join(line for line in lines if line)


def _there(ctx) -> str:
    """What the project already has; no name and no value of it."""
    root = project_root_of(ctx)
    if root is None or not tables_in(root):
        return ""
    has, made = "the user's table", paper.comparisons(root)[:1]
    if made:
        has += ", its comparison with the figure"
    if made and paper.stands(root, made[0]["name"]):
        has += ", and the paragraph in the paper"
    return f"The project already has {has}. Never ask him to add the table again."


def allowance_line(free: tuple[int, int] | None) -> str:
    """What is true about how often this AI may be asked. *free*: the messages
    left after this one, and those of a day (the free messages only)."""
    if free is not None:
        return (
            f"If asked how often you can be asked for free: {free[1]} messages a day, "
            f"and {free[0]} are left today after this one."
        )
    return (
        "If asked how often you can be asked for free: there is no fixed number per "
        "person for this AI. All users share one limit per minute and per day, so "
        "it can be busy. You do not know how much is left today."
    )


def lines_under(turn: SmallTurn, *, begins: bool) -> str:
    """The small print under an answer: the person's data stayed here, and once
    per conversation what this AI does well. "" = nothing to say."""
    lines = []
    if turn.kept_back:
        lines.append(_("The contents of this table were not sent to an outside AI."))
    if begins:
        lines.append(good_at())
    return "\n\n".join(lines)


def good_at() -> str:
    """Said once per conversation: what this AI does well, and what opens more."""
    from apps.infra.llm_app.chat_allowance import BYOK_URL

    return _(
        "With this free AI I do four things well: compare the groups of a table, "
        "write the results into your paper, make the PDF, and show where a number "
        "comes from. For everything else, [your own AI key](%(key)s) or "
        "[a plan](%(plans)s) opens the larger models."
    ) % {"key": BYOK_URL, "plans": _plans_url()}


def _plans_url() -> str:
    from django.urls import reverse

    return reverse("public_app:pricing")


# EOF
