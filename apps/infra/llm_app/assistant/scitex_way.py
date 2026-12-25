"""The pre-call block: code that is not the SciTeX way does not run.

Operator, 2026-12-22 (uids 3492/3495): the pane's agent uses SciTeX tools the
way the paper-scitex-clew capsule makes its agents (AGENTS.scitex.md: figures
through FigRecipe / ``stx.plt``, files through ``stx.io``; never ``savefig``
directly). Before a tool that runs code in the user's SciTeX Workspace
(``AssistantAction.workspace_lint``) runs, every string in its arguments is
checked with the package's own linter, in process
(``scitex_dev.linter.checker.lint_source``: an AST pass, about 1 ms per string
once imported). A finding of :data:`BLOCKING_RULES` refuses the call: nothing
runs, and the model gets a tool error naming the SciTeX way and the figure
tools offered this turn. The default linter configuration is used, so no
project's or the Hub's own exemptions apply.
"""

from __future__ import annotations

import re

from .actions import ActionResult
from .container_operations import FIGURE_GROUPS, first_names

#: The step-log name (``AssistantStep.KIND_CHECK``) of a refused call.
SCITEX_WAY_BLOCK = "scitex_way_block"

#: The linter's rules that refuse a call, and why (their owners: FigRecipe's
#: ``_quality/_import_checker.py`` for I001/I009, scitex-dev's io and
#: figure rules for IO007/FM006).
BLOCKING_RULES = {
    "STX-I001": "imports matplotlib.pyplot directly instead of FigRecipe",
    "STX-I009": "imports seaborn instead of FigRecipe",
    "STX-IO007": "saves a figure with .savefig() instead of FigRecipe / stx.io",
    "STX-FM006": "saves a figure with plt.savefig() (no provenance)",
}
#: ``plt.<call>(`` where nothing brings in FigRecipe: a ``plt`` that is not
#: ``stx.plt`` (the linter cannot see a name that was never imported). A
#: call, so a file name such as ``plt.png`` is not code.
RAW_PLT = re.compile(r"(?<![\w.])plt\.\w+\s*\(")
FIGRECIPE_MARKS = re.compile(r"\b(?:figrecipe|scitex|stx)\b")
RAW_PLT_REASON = "uses plt. without FigRecipe (mirrors STX-I001)"

#: The SciTeX way, said in the operator's words to the model.
SCITEX_WAY = "FigRecipe の道具（figrecipe_*）で作ってください。"


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _config():
    from scitex_dev.linter.config import LinterConfig

    return LinterConfig()


def violations(arguments) -> list[str]:
    """``"<rule id>: <reason>"`` for each way the code in *arguments* is not SciTeX's."""
    from scitex_dev.linter.checker import lint_source

    found: dict[str, str] = {}
    for text in _strings(arguments):
        # A string that is not Python (a title, a path) parses to no finding.
        for issue in lint_source(text, filepath="pane_call.py", config=_config()):
            rule = issue.rule.id
            if rule in BLOCKING_RULES:
                found.setdefault(rule, f"{rule}: {BLOCKING_RULES[rule]}")
        if RAW_PLT.search(text) and not FIGRECIPE_MARKS.search(text):
            found.setdefault("plt", RAW_PLT_REASON)
    return list(found.values())


def refusal(action, arguments, offered) -> ActionResult | None:
    """The tool error of a call whose code is not the SciTeX way, else None.

    Only a tool that runs code in the Workspace is checked; *offered* are
    this turn's actions (their figure tools are named).
    """
    if getattr(action, "workspace_lint", None) is None:
        return None
    found = violations(arguments)
    if not found:
        return None
    tools = [a.name for a in offered if a.package in FIGURE_GROUPS]
    names = first_names(tools) if tools else "none (no FigRecipe tool is offered)"
    return ActionResult(
        {
            "ok": False,
            "refused": SCITEX_WAY_BLOCK,
            "rules": found,
            "error": "Not run: this code is not the SciTeX way ("
            + "; ".join(found)
            + "). Make figures with the FigRecipe tools, data with stx.io. "
            + SCITEX_WAY
            + f" Figure tools offered now: {names}.",
        }
    )


# EOF
