"""The finish gate: deterministic checks before a tool turn's reply is shown.

Operator, 2026-12-22 (uids 3492/3495): 「完了の前のフックで…」. The capsule
experiment's blocking finish gate (stx_gate.py) worked where passive skills
changed nothing. Before the final reply of a turn that offered tools is
shown, :meth:`FinishGate.unmet` checks:

* :data:`NO_TOOL_CLAIM` - the reply says an action was done and no tool was
  called this turn (reply_check.py, #1703);
* :data:`NO_FIGURE` - the user's message asks for a figure
  (:data:`FIGURE_REQUEST`) and no SciTeX tool made one this turn: no figure
  tool (``figrecipe_*``, ``plt_*``) left a figure file in the project (its
  recorded file changes, not its own "ok": run12, 2026-12-22), no app figure operation
  (:func:`makes_app_figure`) succeeded, and no lint-clean code wrote a figure
  file (:data:`FIGURE_SUFFIXES`);
* :data:`LINT_FINDINGS` - SciTeX lint findings of code written this turn
  (lint_feedback.py) that no later rewrite or deletion cleared;
* :data:`FIGURE_WARNINGS` - FigRecipe found something wrong with a figure of
  this turn (its result's ``warnings``, by stable code) and no later figure at
  the same path is free of it. Asked for once: a chart may be meant that way.
  If it stays, a line under the reply says what it is;
* :data:`FOREIGN_IN_REPLY` - the user wrote Japanese and the reply holds
  Chinese or Korean characters (dev, 2026-12-22: 「…は这样です：」) that are neither in
  the conversation nor in a tool's result, where they would be a name or a
  quotation. Asked for once; after that the reply is shown as it is;
* :data:`UNSOURCED_NUMBERS` - the reply gives numbers that stand in nothing the
  model was given (number_check.py). Asked for once; what stays is named in a
  line under the reply;
* :data:`UNCHECKED_NUMBER` - the reply says that a number of the person was
  confirmed or calculated and no step read or calculated anything
  (confirmed_numbers.py). Asked for once; if it stays the reply is replaced;
* :data:`INVENTED_DATA` - the reply presents values as read from a source, no
  tool returned any this turn, and most of them stand nowhere; or tools
  answered and not one of its dated values stands anywhere. Asked for once;
  if it stays the reply is replaced (:func:`.reply_check.invented_data_line`).

On a failure the reply is not shown: the SAME model gets one continuation
message (:meth:`FinishGate.continuation`, "FINISH REFUSED: ..."), at most
``SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS`` times per turn (default 2). After
that the reply is shown with an honest line per unmet check
(:meth:`FinishGate.shown`); a no-tool claim is replaced, not followed, as
#1703 does. turn.py logs each refusal as a ``check`` step named
:data:`FINISH_GATE`. No other model is ever called.
"""

from __future__ import annotations

import json
import re

from django.conf import settings
from django.utils.translation import gettext_noop

from .confirmed_numbers import UNCHECKED_NUMBER, confirms_a_number, unchecked_line
from .container_operations import FIGURE_GROUPS, first_names
from .number_check import INVENTED_DATA, UNSOURCED_NUMBERS, NumberSources
from .reply_check import (
    EMPTY_REPLY,
    FOREIGN_IN_REPLY,
    NO_TOOL_CLAIM,
    NO_CHANGE_MADE,
    NO_TOOL_EDIT,
    UNKNOWN_VERSION,
    not_japanese,
    claims_done,
    claims_edit,
    empty_reply_line,
    invented_data_line,
    is_japanese,
    no_tool_called_line,
    new_versions,
    nothing_changed_line,
    unknown_version_line,
    versions_in,
)
from .skill_budget import is_read

#: The step-log name of a refusal (``status="refused"``) and of a reply shown
#: after the cap with its checks unmet (``status="unmet"``).
FINISH_GATE = "finish_gate"
NO_FIGURE = "no_figure"
LINT_FINDINGS = "lint_findings"
FIGURE_WARNINGS = "figure_warnings"
DEFAULT_ROUNDS = 2

#: A user's message that asks to MAKE a figure: a making verb before the
#: figure word, not the word alone ("add the figure to the manuscript",
#: 「図を挿入して」 and "figure out" ask for no new figure). ``図`` not after a
#: character that makes another word (意図 intent, 地図 map, 指図, 合図, 系図, 企図).
FIGURE_REQUEST = re.compile(
    r"\b(?:make|create|draw|generate|produce|render)\b[^.?!\n]{0,40}?"
    r"\b(?:figure|plot|graph|chart|histogram|heatmap)s?\b"
    r"|\bplot\s+(?:the|this|these|that|my|our|a|an|it|them)\b|\bvisuali[sz]e\b"
    r"|(?<![意地指合系企])(?:図|グラフ|チャート|ヒストグラム|プロット|ヒートマップ)"
    r"[^。？！\n]{0,8}?(?:作|描|生成|出力)"
    r"|(?<![意地指合系企])(?:図|グラフ|チャート)に(?:して|する)"
    r"|プロットして|作図|可視化",
    re.IGNORECASE,
)
#: Files that are a figure when lint-clean code (or an app operation) wrote them.
FIGURE_SUFFIXES = (".png", ".jpg", ".jpeg", ".svg", ".pdf", ".tif", ".tiff")
#: Resources of an app operation (``<package>.<resource>.<verb>``) that are
#: figures: the Hub's own app operations are SciTeX tools, and one that
#: writes such a resource satisfies a figure request (coordinator decision,
#: 2026-12-22). What the check stops is raw plotting code and claims.
FIGURE_RESOURCES = frozenset(
    {"figure", "figures", "plot", "plots", "chart", "charts", "graph", "graphs"}
)

_NO_FIGURE_LINE = gettext_noop(
    "Not done in this reply: no figure was made with FigRecipe."
)
_NUMBERS_LINE = gettext_noop("Numbers without a source found: %(numbers)s")
_LINT_LINE = gettext_noop(
    "Not done in this reply: SciTeX lint findings remain in %(files)s."
)

#: Without it the next reply apologised for numbers nobody had seen
#: (dev, 2026-12-23: 「先ほどの返信に書いた数値は…」).
_UNSEEN = (
    "The user has not seen the refused reply: answer as if for the first time "
    "and do not mention it, its values or this message."
)

#: FigRecipe's warning codes (``figrecipe._quality._figure_warnings.CODES``, a
#: stable interface) and what the user reads when one stays. A code this Hub
#: does not know is passed to the model only.
_FIGURE_WARNING_LINES = {
    "bar_axis_not_zero": gettext_noop(
        "About the figure: the bars' axis does not start at 0, so differences "
        "look larger than they are."
    ),
    "marks_outside_axes": gettext_noop(
        "About the figure: some marks are drawn outside the axes."
    ),
    "tick_labels_overlap": gettext_noop(
        "About the figure: some axis labels overlap."
    ),
    "missing_glyphs": gettext_noop(
        "About the figure: some characters are shown as empty boxes."
    ),
}


def warnings_of(result) -> tuple[str, list[dict]] | None:
    """``(the figure's path, its warnings)`` of a figure tool's result, or None
    when the tool reports none (FigRecipe before 0.55)."""
    report = result.data.get("result")
    if not isinstance(report, dict) or not isinstance(report.get("warnings"), list):
        return None
    found = [w for w in report["warnings"] if isinstance(w, dict) and w.get("code")]
    return str(report.get("image_path") or ""), found


def unsourced_line(numbers: list[str], *, japanese: bool) -> str:
    """The line under a reply that names its *numbers* without a source."""
    from django.utils.translation import gettext as _

    return _(_NUMBERS_LINE) % {"numbers": ("、" if japanese else ", ").join(numbers)}


def finish_rounds() -> int:
    """``SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS`` (default 2; 0 = never refuse)."""
    try:
        value = int(
            getattr(settings, "SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS", DEFAULT_ROUNDS)
        )
    except (TypeError, ValueError):
        return DEFAULT_ROUNDS
    return value if value >= 0 else DEFAULT_ROUNDS


def request_text(messages: list[dict]) -> str:
    """The text of the user's latest message (a multimodal one's text parts)."""
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, list):
            return " ".join(
                str(p.get("text") or "") for p in content if isinstance(p, dict)
            )
        return str(content or "")
    return ""


def asks_for_figure(text: str) -> bool:
    return bool(FIGURE_REQUEST.search(text or ""))


def _wrote_figure_file(result) -> bool:
    return any(
        c.event != "delete" and c.path.lower().endswith(FIGURE_SUFFIXES)
        for c in result.changed
    )


#: Verbs of app operations that change nothing.
READING_VERBS = frozenset({"list", "get", "search", "find", "show", "read", "export"})


def only_reads(action) -> bool:
    """Whether a successful call of *action* leaves everything as it was."""
    if action.needs_edit:
        return False
    if action.operation:
        return action.operation.split(".")[-1] in READING_VERBS
    return action.package in FIGURE_GROUPS or is_read(action)


def makes_app_figure(action, result) -> bool:
    """Whether a successful app operation made a figure (a SciTeX tool too).

    App operation results carry no standard output-file field
    (``app_operations.run_operation`` returns the handler's own ``data``), so
    the operation decides by its own id, ``<package>.<resource>.<verb>``: a
    resource of :data:`FIGURE_RESOURCES` with a verb that writes and does
    not delete (``needs_edit`` and not ``destructive``). One that wrote a
    figure file (:data:`FIGURE_SUFFIXES`) counts too.
    """
    if not action.operation:
        return False
    parts = action.operation.split(".")
    resource = parts[-2].lower() if len(parts) >= 2 else ""
    if resource in FIGURE_RESOURCES and action.needs_edit and not action.destructive:
        return True
    return _wrote_figure_file(result)


class FinishGate:
    """What one turn did, and whether its reply may be shown."""

    def __init__(self, messages: list[dict], actions, *, called: bool = False):
        request = request_text(messages)
        self.figure_request = asks_for_figure(request)
        self.japanese = is_japanese(request)
        #: Chinese and Korean characters the reply may repeat: they were given to it.
        self.given = set(not_japanese(json.dumps(messages, ensure_ascii=False)))
        self.rewrite_asked = False
        self.figure_tools = [a.name for a in actions if a.package in FIGURE_GROUPS]
        self.called = called
        #: The versions the model was told of: by the system text, the user and
        #: this turn's results, not by its own earlier answers.
        self.versions = versions_in(
            json.dumps(
                [m.get("content") for m in messages if m.get("role") != "assistant"],
                ensure_ascii=False,
            )
        )
        #: Whether a step that may change something succeeded.
        self.changed = called
        #: Every file change of the turn, for the words after a failure.
        self.changes: list = []
        self.figure_made = False
        #: path -> finding lines of code still unaddressed.
        self.findings: dict[str, list[str]] = {}
        #: figure path -> FigRecipe's warnings about the figure now there.
        self.warnings: dict[str, list[dict]] = {}
        self.warnings_asked = False
        self.edit_asked = False
        self.numbers = NumberSources(messages)
        self.numbers_asked = False
        self.refusals = 0

    def saw(self, action, result, status: str) -> None:
        """One tool call of this turn and its result."""
        # Reading a skill page does nothing: it is not a tool behind a
        # "done" claim (skill_budget.py).
        if not is_read(action):
            self.called = True
        if result is not None:
            data = json.dumps(result.data, ensure_ascii=False, default=str)
            self.versions.update(int(n) for n in re.findall(r"\d{1,6}", data))
            changes = action is not None and not only_reads(action)
            self.numbers.add(
                data, changes=changes, read=status == "ok" and not is_read(action)
            )
        if self.japanese and result is not None:
            data = json.dumps(result.data, ensure_ascii=False, default=str)
            self.given.update(not_japanese(data))
        if result is not None:
            self.changes += result.changed
        if action is None or status != "ok":
            return
        if not only_reads(action):
            self.changed = True
        if action.package in FIGURE_GROUPS and _wrote_figure_file(result):
            # A figure tool's "ok" is its claim; the figure file in the
            # project after the step (file_changes.recorded) is the evidence.
            self.figure_made = True
        if action.package in FIGURE_GROUPS and (report := warnings_of(result)):
            path, found = report
            self.warnings.pop(path, None)
            if found:
                self.warnings[path] = found
        if makes_app_figure(action, result):
            self.figure_made = True  # the Hub's own app figure operation
        for change in result.changed:
            if change.event == "delete":
                self.findings.pop(change.path, None)
                self.warnings.pop(change.path, None)
        report = result.lint
        if report is None or report.error:
            return
        for path, issues in report.files.items():
            lines = [f"{path}:{i.get('line')} {i.get('rule_id')}" for i in issues]
            if lines:
                self.findings[path] = lines
            else:
                self.findings.pop(path, None)
        if not report.findings and _wrote_figure_file(result):
            self.figure_made = True  # lint-clean code wrote a figure file

    def unmet(self, text: str) -> list[str]:
        """The checks the reply *text* fails ([] = it may be shown)."""
        if not text.strip():
            return [EMPTY_REPLY]
        failed = []
        unknown = new_versions(text) - self.versions
        if not self.called and (claims_done(text) or unknown):
            failed.append(NO_TOOL_CLAIM)
        elif not self.called and claims_edit(text):
            failed.append(NO_TOOL_EDIT)
        elif self.called and not self.changed and claims_edit(text):
            failed.append(NO_CHANGE_MADE)
        elif self.called and unknown:
            failed.append(UNKNOWN_VERSION)
        if NO_TOOL_CLAIM in failed:
            pass  # replaced as a whole; its numbers are not looked at
        elif self.numbers.invented(text):
            failed.append(INVENTED_DATA)
        elif not self.numbers.read and confirms_a_number(text, self.numbers.question):
            failed.append(UNCHECKED_NUMBER)
        elif self.numbers.missing(text):
            failed.append(UNSOURCED_NUMBERS)
        if self.figure_request and not self.figure_made:
            failed.append(NO_FIGURE)
        if self.findings:
            failed.append(LINT_FINDINGS)
        if self.warnings:
            failed.append(FIGURE_WARNINGS)
        if self.japanese and not self.rewrite_asked and self._foreign(text):
            failed.append(FOREIGN_IN_REPLY)
        return failed

    def _foreign(self, text: str) -> list[str]:
        return [c for c in not_japanese(text) if c not in self.given]

    def may_refuse(self, unmet: list[str]) -> bool:
        asked = {FIGURE_WARNINGS} if self.warnings_asked else set()
        asked |= {NO_TOOL_EDIT, NO_CHANGE_MADE, UNKNOWN_VERSION} if self.edit_asked else set()
        if self.numbers_asked:
            asked |= {UNSOURCED_NUMBERS, INVENTED_DATA, UNCHECKED_NUMBER}
        if set(unmet) <= asked:
            return False  # asked about once; now it is said
        return self.refusals < finish_rounds()

    def continuation(self, text: str, unmet: list[str]) -> list[dict]:
        """The refused reply and the ONE message that asks the same model again."""
        self.refusals += 1
        reasons = []
        if EMPTY_REPLY in unmet:
            text = "(no text)"  # some providers refuse an empty message
            reasons.append(
                "your reply was empty. Do what the user asked with the tools, or "
                "answer in words"
            )
        if NO_TOOL_CLAIM in unmet:
            reasons.append(
                "your reply says something was done, but you called no tool in "
                "this answer"
            )
        if NO_TOOL_EDIT in unmet:
            self.edit_asked = True
            reasons.append(
                "your reply says something was edited or written, but you called "
                "no tool in this answer. If it is in the project, do it now with "
                "the tool; if the whole new text stands in your reply, give the "
                "reply again as it is"
            )
        if NO_CHANGE_MADE in unmet:
            self.edit_asked = True
            reasons.append(
                "your reply says something was edited or written, but no step of "
                "this answer changed anything: your tools only read, or failed. "
                "Do it now with the tool, or say what failed and why"
            )
        if UNKNOWN_VERSION in unmet:
            self.edit_asked = True
            reasons.append(
                "your reply names a new version that no tool returned in this "
                "answer. Name only the version a result shows"
            )
        if UNSOURCED_NUMBERS in unmet:
            self.numbers_asked = True
            reasons.append(
                "your reply gives numbers that stand neither in a result of this "
                "answer nor in the text you were given: "
                f"{', '.join(self.numbers.missing(text))}. Your earlier answers "
                "are no source. Look them up with a tool, or leave them out; if "
                "you calculated one, name the numbers it comes from"
            )
        if UNCHECKED_NUMBER in unmet:
            self.numbers_asked = True
            reasons.append(
                "your reply says that a number was confirmed or calculated, but no "
                "step of this answer read or calculated anything. The user typed "
                "that number. Read or calculate it with a tool now, or say that you "
                "have not checked it and offer to calculate it"
            )
        if INVENTED_DATA in unmet:
            self.numbers_asked = True
            returned = (
                "the tools of this answer returned no such value"
                if self.numbers.read
                else "no tool returned any data in this answer"
            )
            reasons.append(
                "your reply presents values as if they had been read, but "
                f"{returned}: "
                f"{', '.join(self.numbers.missing(text))}. Your earlier answers "
                "are no source. Read the source with a tool now (if a result names "
                "a file, read that file) and give its values, or say that you could not read it and give no values. "
                "Only if the user asked for no material of theirs: say in the "
                "reply that the values are general knowledge or examples"
            )
        if NO_FIGURE in unmet:
            tools = first_names(self.figure_tools) or "none is offered"
            reasons.append(
                "the user asked for a figure and no FigRecipe tool left a figure "
                "file in the project in this answer (a tool's ok is not a file; "
                f"your figure tools: {tools})"
            )
        if LINT_FINDINGS in unmet:
            found = "; ".join(
                line for lines in self.findings.values() for line in lines
            )
            reasons.append(f"SciTeX lint findings remain unaddressed: {found}")
        if FIGURE_WARNINGS in unmet:
            self.warnings_asked = True
            found = "; ".join(
                f"{path}: {w.get('message') or w['code']}"
                for path, warnings in self.warnings.items()
                for w in warnings
            )
            reasons.append(
                f"FigRecipe warns about your figure: {found} Draw it again "
                "without the problem at the same path; if the user asked for it "
                "to be so, keep it and tell the user"
            )
        remedy = "Fix it with the tools, or say plainly what you could not do."
        if FOREIGN_IN_REPLY in unmet:
            self.rewrite_asked = True
            characters = "".join(self._foreign(text))
            reasons.append(
                "the user wrote in Japanese and your reply holds "
                f"characters that Japanese does not use ({characters})"
            )
            rewrite = (
                "Write the whole reply again in natural Japanese, with the same "
                "facts, numbers and links."
            )
            only = unmet == [FOREIGN_IN_REPLY]
            remedy = f"{rewrite} Call no tool." if only else f"{remedy} {rewrite}"
        return [
            {"role": "assistant", "content": text},
            {
                "role": "system",
                "content": "FINISH REFUSED: "
                + "; ".join(reasons)
                + f". {remedy} {_UNSEEN}",
            },
        ]

    def shown(self, text: str, unmet: list[str], language: str | None) -> str:
        """The reply shown after the cap: an honest line per unmet check."""
        from django.utils import translation
        from django.utils.translation import gettext as _

        if EMPTY_REPLY in unmet:
            return empty_reply_line(language, changed=self.changed)
        if NO_TOOL_CLAIM in unmet:
            text = no_tool_called_line(language)
        elif INVENTED_DATA in unmet:
            text = invented_data_line(language)
        elif UNCHECKED_NUMBER in unmet:
            text = unchecked_line(language)
        lines = [text]
        if NO_TOOL_EDIT in unmet:
            # First: a reader who sees "I edited it" may stop there.
            lines.insert(0, no_tool_called_line(language))
        if NO_CHANGE_MADE in unmet:
            lines.insert(0, nothing_changed_line(language))
        if UNKNOWN_VERSION in unmet:
            lines.insert(0, unknown_version_line(language))
        with translation.override(language or translation.get_language()):
            if UNSOURCED_NUMBERS in unmet:
                missing = self.numbers.missing(text)
                lines.append(unsourced_line(missing, japanese=self.japanese))
            if NO_FIGURE in unmet:
                lines.append(_(_NO_FIGURE_LINE))
            if LINT_FINDINGS in unmet:
                files = ", ".join(sorted(self.findings))
                lines.append(_(_LINT_LINE) % {"files": files})
            if FIGURE_WARNINGS in unmet:
                codes = {w["code"] for found in self.warnings.values() for w in found}
                lines += [
                    _(line)
                    for code, line in _FIGURE_WARNING_LINES.items()
                    if code in codes
                ]
        return "\n\n".join(line for line in lines if line)


# EOF
