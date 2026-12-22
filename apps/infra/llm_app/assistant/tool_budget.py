"""The tools one request carries: the page's own, then the most relevant few.

Measured on dev, 2026-12-22 (user cc-cloud-check): the container catalogue
listed 474 tools and the pane offered 228 of them (210 figure tools), 347 KB
of tool definitions. Groq refused every figure turn before the model answered:
228 tools for their count (``maximum number of items is 128``), 128 and even
64 for their tokens (an 8000 tokens-per-minute limit, 26278 and 12279
requested). A destination with a larger context reads more, but none reads
the whole catalogue. So each request carries what fits the serving
destination's budget (``AssistantDestination.tool_budget``: a count and the
estimated tokens of the definitions):

1. the page's own actions (app operations, project files, the Hub's own:
   everything not run in the container), in their order, while they fit;
2. then the container tools, best first by a deterministic relevance score:
   the words of the user's latest message (Japanese mapped to English by
   :data:`KEYWORDS`) and, weighted less, the page's app, against each tool's
   name and description, a figure tool (:data:`.container_operations.
   FIGURE_GROUPS`) also counting the figure words;
3. a figure request whose figure tools did not fit gets the best
   :data:`MIN_FIGURE_TOOLS` of them first, before the rest.

A toolset that already fits is sent unchanged. When tools are left out, one
step is logged (``AssistantStep`` kind ``check``, name ``tool_budget``) with
how many were offered of how many, and the budget. Nothing selects a tool by a
provider's name: the budget is the destination's configuration.

A tool left out cannot be called this turn (the turn answers "Unknown
action."); the next message is ranked afresh.
"""

from __future__ import annotations

import json
import logging
import re

from .actions import ActionContext, AssistantAction

logger = logging.getLogger(__name__)

#: The step name of a trimmed toolset.
TOOL_BUDGET = "tool_budget"
#: Figure tools kept for a figure request, whatever else has to give way.
MIN_FIGURE_TOOLS = 3
#: Weight of a word of the user's message; a word of the page's app counts 1.
MESSAGE_WEIGHT = 2

# fmt: off
#: The words that make a request a figure request, and that every figure
#: tool is also described by.
FIGURE_WORDS = frozenset({
    "figure", "plot", "chart", "graph", "visualize", "visualization",
    "diagram", "plt", "figrecipe",
})
#: Japanese (and a few English) words of a request, and the English words of
#: tool names and descriptions they mean. Matched as substrings, since
#: Japanese has no spaces.
KEYWORDS = {
    "図": FIGURE_WORDS, "グラフ": FIGURE_WORDS, "プロット": FIGURE_WORDS,
    "可視化": FIGURE_WORDS, "描": FIGURE_WORDS, "チャート": FIGURE_WORDS,
    "visualis": FIGURE_WORDS,
    "集計": {"stats", "statistics", "statistical", "summary", "describe",
             "aggregate", "test"},
    "統計": {"stats", "statistics", "statistical", "test"},
    "検定": {"stats", "statistical", "test"},
    "相関": {"stats", "correlation"},
    "平均": {"stats", "mean", "describe"},
    "アンケート": {"survey", "questionnaire", "stats", "data"},
    "表": {"table", "csv"},
    "データ": {"data", "dataset"},
    "論文": {"writer", "manuscript", "paper"},
    "原稿": {"writer", "manuscript"},
    "文献": {"scholar", "paper", "literature", "citation", "bibtex"},
    "引用": {"scholar", "citation", "bibtex", "reference"},
    "ファイル": {"file", "io"},
    "保存": {"save", "io"},
    "読み込": {"load", "read", "io"},
}
#: Words that say nothing about a tool.
STOPWORDS = frozenset({
    "a", "an", "the", "of", "to", "in", "on", "for", "and", "or", "is", "it",
    "me", "my", "with", "from", "by", "as", "at", "be", "this", "that",
    "please", "make", "create", "can", "you", "scitex",
})
# fmt: on

_WORD = re.compile(r"[a-z0-9]+")


def words(text: str) -> set[str]:
    """The lower-case Latin words of *text*, with a plural ``s`` dropped,
    plus the English words its Japanese keywords mean (:data:`KEYWORDS`)."""
    lowered = (text or "").lower()
    found = set()
    for word in _WORD.findall(lowered):
        if word in STOPWORDS or len(word) < 2:
            continue
        found.add(word)
        if len(word) > 3 and word.endswith("s"):
            found.add(word[:-1])
    for key, meant in KEYWORDS.items():
        if key in lowered:
            found.update(meant)
    return found


def _tool_words(action: AssistantAction) -> set[str]:
    from .container_operations import FIGURE_GROUPS

    found = words(f"{action.name.replace('_', ' ')} {action.description}")
    if action.package in FIGURE_GROUPS:
        found |= FIGURE_WORDS
    return found


def relevance(action: AssistantAction, request: set[str], page: set[str]) -> int:
    """How well *action* matches the request's words (and the page's app)."""
    own = _tool_words(action)
    return MESSAGE_WEIGHT * len(own & request) + len(own & page)


def definition_tokens(action: AssistantAction) -> int:
    """The estimated tokens of *action*'s tool definition, by the estimate the
    history budget uses (``views.chat_prompt.estimate_tokens``)."""
    from apps.infra.llm_app.views.chat_prompt import estimate_tokens

    return estimate_tokens(json.dumps(action.tool(), ensure_ascii=False))


def _fill(order, cost, max_tools: int, token_cap: int) -> set[str]:
    """Names of *order*'s actions, taken in turn while each still fits."""
    chosen, used = set(), 0
    for action in order:
        if len(chosen) >= max_tools:
            break
        if used + cost[action.name] > token_cap:
            continue
        chosen.add(action.name)
        used += cost[action.name]
    return chosen


def select(
    actions: list[AssistantAction],
    *,
    message: str,
    page_app: str = "",
    max_tools: int,
    token_cap: int,
) -> tuple[list[AssistantAction], dict]:
    """``(offered, report)``: the actions within the budget, in their order.

    *report* is empty when everything fits (nothing left out), else what the
    ``tool_budget`` step records.
    """
    from .container_operations import FIGURE_GROUPS

    cost = {a.name: definition_tokens(a) for a in actions}
    total = sum(cost.values())
    if len(actions) <= max_tools and total <= token_cap:
        return list(actions), {}
    request = words(message)
    page = words(page_app) - request
    score = {a.name: relevance(a, request, page) for a in actions}
    core = [a for a in actions if not a.container]
    # Best first; equal scores keep the catalogue's order (sorted is stable).
    ranked = sorted((a for a in actions if a.container), key=lambda a: -score[a.name])
    chosen = _fill(core + ranked, cost, max_tools, token_cap)
    figures = [a for a in ranked if a.package in FIGURE_GROUPS]
    figure_request = bool(request & FIGURE_WORDS)
    if figure_request and figures and not any(a.name in chosen for a in figures):
        first = figures[:MIN_FIGURE_TOOLS]
        chosen = _fill(first + core + ranked, cost, max_tools, token_cap)
    offered = [a for a in actions if a.name in chosen]
    report = {
        "offered": len(offered),
        "of": len(actions),
        "max_tools": max_tools,
        "tool_tokens": token_cap,
        "estimated_tokens": sum(cost[a.name] for a in offered),
        "requested_tokens": total,
        "figure_request": figure_request,
        "left_out_core": [a.name for a in core if a.name not in chosen],
    }
    return offered, report


def fit_toolset(
    ctx: ActionContext, entry, actions: list[AssistantAction], message: str
) -> list[AssistantAction]:
    """The actions *entry* is sent for *message*; a trimmed set is logged."""
    from .app_operations import page_package
    from .turn_rounds import _record

    if not actions:
        return actions
    max_tools, token_cap = entry.tool_budget()
    offered, report = select(
        actions,
        message=message,
        page_app=page_package(ctx.page) or "",
        max_tools=max_tools,
        token_cap=token_cap,
    )
    if report:
        _record(
            ctx, entry, kind="check", name=TOOL_BUDGET, status="ok", arguments=report
        )
        logger.info(
            "assistant tool budget: offered %d of %d (max %d tools, %d tokens)",
            report["offered"],
            report["of"],
            max_tools,
            token_cap,
        )
    return offered


# EOF
