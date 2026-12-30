# Assistant pane: the SciTeX-way gates

Operator, 2026-12-22 (uids 3492/3495): the SciTeX Cloud Agent pane uses SciTeX
tools the way the paper-scitex-clew capsule experiment makes its agents. There,
passive skills alone changed nothing (docs/dev-runs/2026-11-18-capsule-batch2.md);
a short rule, lint feedback after each tool and a blocking finish gate worked.
The pane has the same three, on every turn that offers tools
(see [assistant-actions.md](assistant-actions.md) for tools and turns).

## 1. The rule

One line of `ACTION_RULES` (`assistant/turn_texts.py`): figures with the
FigRecipe tools (`figrecipe_*`), never raw matplotlib, seaborn or `savefig`;
data with `stx.io`; report only what the tools returned.

## 2. The pre-call block (`assistant/scitex_way.py`)

Before a tool that runs code in the user's SciTeX Workspace (a container tool:
`AssistantAction.workspace_lint` is set) runs, every string in its arguments
is linted in process by the package's own linter
(`scitex_dev.linter.checker.lint_source`, default configuration, ~1 ms). A
finding of `BLOCKING_RULES` (STX-I001 matplotlib.pyplot, STX-I009 seaborn,
STX-IO007 / STX-FM006 savefig), or `plt.<call>(` with nothing that brings in
FigRecipe, refuses the call: nothing runs, the model gets a tool error with
「FigRecipe の道具（figrecipe_*）で作ってください。」 and the figure tools offered
this turn, and a `check` step `scitex_way_block` (status `refused`) is logged.

## 3. Lint feedback (`assistant/lint_feedback.py`)

`file_changes.recorded` hands the step runner the files the step created,
modified or deleted. After a container tool returns ok, its changed `.py`
files are linted WHERE THE TOOL RAN: `LINT_SOURCE` runs
`scitex-dev linter validate-files <file> --json --severity warning` inside
the user's Workspace through the tool's own run path
(`container_run.run_where_tools_run`), never on the Hub server's tree. The
findings (`<file>:<line> <rule id> <message>`, at most
`SCITEX_HUB_ASSISTANT_LINT_FEEDBACK_LINES`, default 12) are appended to the
result the model reads as `scitex_lint`. A linter that cannot run there is one
line saying why (for example "scitex-dev is not installed in this image").

## 4. The finish gate (`assistant/finish_gate.py`)

Before the final reply is shown, deterministic checks:

* `no_tool_claim` - the reply says something was done and no tool was called
  (`reply_check.py`); a `skill_read` call does not count, since reading a
  skill page does nothing (`skill_budget.py`);
* `no_figure` - the user's message asks to make a figure (`FIGURE_REQUEST`: a
  making verb with a figure word, 図を作って, グラフにして, 可視化 ...) and no
  SciTeX tool made one: no writing figure tool (`figrecipe_*`, `plt_*`), no
  Hub app figure operation (its id's resource is a figure, `figures`,
  `plots`, `charts`, `graphs`, with a writing, non-deleting verb, or it wrote
  a figure file: app results carry no standard output field), and no
  lint-clean code that wrote a figure file. Raw plotting code is refused
  before it runs, so it never satisfies this;
* `lint_findings` - findings from step 3 that no later clean rewrite or
  deletion cleared.

A failed reply is not shown: the SAME model gets the reply back with one
message "FINISH REFUSED: ...; Fix it with the tools, or say plainly what you
could not do.", at most `SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS` times (default
2; 0 never asks again). After the cap the reply is shown with an honest line
per unmet check (a no-tool claim is replaced, not followed). Each refusal is a
`check` step `finish_gate` (status `refused`), the shown-unmet end one with
status `unmet`. No other model is ever called. A turn without tools is not
checked.

Tests: `tests/apps/llm_app/test_assistant_scitex_way_gates.py`,
`tests/apps/llm_app/test_assistant_finish_gate.py`.
