"""The texts around a small AI's answer: what it is told, and the small print."""

from __future__ import annotations

from django.utils.translation import gettext as _

from . import paper
from .request import SmallTurn, tables_in
from .step_base import project_root_of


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
        "Never describe a menu, a page or a setting that is not named here.",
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
    text = f"The project already has {has}. Never ask him to add the table again."
    if made:
        text += (
            " You see neither the table nor the result. If asked about them, say so: "
            "the server itself answers which rows were used, which test and why, the "
            "means and the difference, when the user asks it in one short question."
        )
    return text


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
