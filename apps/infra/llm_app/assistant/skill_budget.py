"""What reading a skill page may cost one turn (skill_reader.py).

Coordinator review, 2026-12-22: the rule "read SKILL.md, then the MCP page"
must not eat the turn. A turn runs at most ``SCITEX_HUB_ASSISTANT_MAX_STEPS``
actions (8), and on a destination without a known context one result is
2,400 characters, so FigRecipe's SKILL.md (5.4 KB) and ``12_mcp-tools``
(3.8 KB) cost a small model about five calls. So:

* a ``skill_read`` call does not count towards the turn's action limit; it
  has its own cap, :func:`read_cap` per turn
  (``SCITEX_HUB_ASSISTANT_SKILL_READS_PER_TURN``, default 4). A read past it
  runs nothing and says to go on with the task (:func:`read_limit_result`);
* a skill page gets its own result allowance, :func:`page_budget`
  (``SCITEX_HUB_ASSISTANT_SKILL_RESULT_CHARS``, default 6,500 characters:
  either page whole in one call), never below the destination's own result
  budget and, for a known context, never above that context in characters;
* a destination with a small budget (:func:`small_budget`: no known
  context and no ``result_chars``, the deployment default sized for a
  per-minute token limit such as Groq's 8,000 TPM) gets the compact index:
  no page list, and the figure rule asks for the MCP page only.

A turn whose only calls were skill reads has done nothing: the finish gate
does not count them as a tool behind a "done" claim (finish_gate.py).
"""

from __future__ import annotations

from django.conf import settings

from apps.infra.hub_api.find_tools import FIND

from .actions import ActionContext, ActionResult, max_result_chars

#: The pane's one skill reader (skill_reader.py).
TOOL_NAME = "skill_read"
DEFAULT_READS_PER_TURN = 4
DEFAULT_PAGE_CHARS = 6_500


def _positive(name: str, default: int) -> int:
    try:
        value = int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def read_cap() -> int:
    """Skill reads one turn may run (outside its action limit)."""
    return _positive(
        "SCITEX_HUB_ASSISTANT_SKILL_READS_PER_TURN", DEFAULT_READS_PER_TURN
    )


def page_chars() -> int:
    """Characters of one skill page's result (before the destination's floor)."""
    return _positive("SCITEX_HUB_ASSISTANT_SKILL_RESULT_CHARS", DEFAULT_PAGE_CHARS)


def page_budget(ctx: ActionContext) -> int:
    """Characters one skill read may return to the model serving *ctx*."""
    base = getattr(ctx, "result_budget", None) or max_result_chars()
    allowance = max(base, page_chars())
    context = getattr(ctx, "context_tokens", 0) or 0
    return min(allowance, max(base, context)) if context > 0 else allowance


def is_read(action) -> bool:
    """Whether *action* only looks something up for the model: the skill reader
    or the search for a tool. Neither is one of the turn's actions."""
    return getattr(action, "name", None) in (TOOL_NAME, FIND)


def small_budget(entry) -> bool:
    """Whether destination *entry* runs on the deployment's small defaults
    (no known context, no result size of its own)."""
    return entry is not None and entry.result_budget() is None


def read_limit_result(cap: int) -> ActionResult:
    """The result of a skill read past :func:`read_cap`: nothing is read."""
    return ActionResult(
        {
            "ok": False,
            "refused": "skill_read_limit",
            "error": f"Not read: this answer's {cap} skill reads are used. Go on "
            "with the task using what you have read.",
        }
    )


# EOF
