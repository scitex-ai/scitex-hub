"""SciTeX lint of the code a container tool wrote, fed back to the model.

Operator, 2026-12-22 (uids 3492/3495): the pane's agent lacks what the
paper-scitex-clew capsule gave its agents, 「完了の前のフックで…リントの結果を
フィードバックで返す」. There (plugins/stx-lint-feedback, stx_gate.py) every
tool result carries ``scitex-dev linter validate-files --json`` findings of the
scripts that changed; passive skills alone changed nothing.

Here, after a container tool (``AssistantAction.workspace_lint``) returns ok,
the code files it created or modified (``file_changes.recorded``, step_runner)
are linted WHERE THE TOOL RAN: :data:`LINT_SOURCE` runs inside the user's
SciTeX Workspace through the tool's own run path
(``container_run.run_where_tools_run``), never on the Hub server's tree. Its
findings (rule id, file:line, message; at most
``SCITEX_HUB_ASSISTANT_LINT_FEEDBACK_LINES``) are appended to the result the
model reads; a linter that cannot run there is one line saying so, never a
silent skip. The finish gate (finish_gate.py) refuses to finish while they
remain.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from pathlib import Path

from django.conf import settings

logger = logging.getLogger("scitex")

#: Suffixes of the changed files that are linted.
LINTED_SUFFIXES = (".py",)
#: Findings of this severity and above are reported (``--severity``).
REPORTED_SEVERITY = "warning"
DEFAULT_FEEDBACK_LINES = 12
#: Seconds the lint of one step may take in the Workspace.
LINT_TIMEOUT_SECONDS = 120
#: The prefix of :data:`LINT_SOURCE`'s one result line.
LINT_MARK = "@@SCITEX_LINT_RESULT@@"

LINT_SOURCE = r"""
import json, os, shutil, subprocess, sys, time

MARK = "@@SCITEX_LINT_RESULT@@"


def emit(out):
    print(MARK + json.dumps(out, default=str), flush=True)


def linter():
    beside = os.path.join(os.path.dirname(sys.executable), "scitex-dev")
    return beside if os.path.exists(beside) else shutil.which("scitex-dev")


def lint(exe, path, severity, seconds):
    done = subprocess.run(
        [exe, "linter", "validate-files", path, "--json", "--severity", severity],
        capture_output=True, text=True, timeout=max(1.0, seconds),
    )
    try:
        doc = json.loads(done.stdout)
    except ValueError:
        tail = (done.stderr or done.stdout).strip()[-300:]
        raise RuntimeError(f"exit {done.returncode} on {path}: {tail}")
    issues = []
    for key, entry in doc.items():
        if not key.startswith("_") and isinstance(entry, dict):
            issues += entry.get("issues") or []
    return [
        {k: i.get(k) for k in ("rule_id", "line", "message", "severity")}
        for i in issues
    ]


def main(argv):
    timeout, severity, dirs, files = 60.0, "warning", [], []
    while argv:
        flag = argv.pop(0)
        if flag in ("--timeout", "--severity", "--cd") and argv:
            value = argv.pop(0)
            if flag == "--timeout":
                timeout = float(value)
            elif flag == "--severity":
                severity = value
            else:
                dirs.append(value)
        else:
            files.append(flag)
    here = next((d for d in dirs if os.path.isdir(d)), None)
    if dirs and here is None:
        emit({"error": "the project folder is not visible (looked in "
              + ", ".join(dirs) + ")"})
        return
    if here:
        os.chdir(here)
    exe = linter()
    if not exe:
        emit({"error": "scitex-dev is not installed in this image"})
        return
    end = time.monotonic() + timeout
    found = {}
    try:
        for path in files:
            found[path] = lint(exe, path, severity, end - time.monotonic())
    except subprocess.TimeoutExpired:
        emit({"error": f"no answer within {timeout:.0f} s"})
        return
    except Exception as exc:
        emit({"error": f"{type(exc).__name__}: {exc}"[:400]})
        return
    emit({"files": found})


main(sys.argv[1:])
"""


@dataclasses.dataclass(frozen=True)
class LintReport:
    """``files``: path -> findings (``rule_id``, ``line``, ``message``);
    ``error``: why the linter could not run ("" = it ran)."""

    files: dict = dataclasses.field(default_factory=dict)
    error: str = ""

    @property
    def findings(self) -> list[str]:
        """Every finding as ``<file>:<line> <rule id> <message>``."""
        return [
            f"{path}:{i.get('line')} {i.get('rule_id')} {i.get('message')}"
            for path, issues in sorted(self.files.items())
            for i in issues
        ]


def feedback_lines() -> int:
    """``SCITEX_HUB_ASSISTANT_LINT_FEEDBACK_LINES`` (default 12)."""
    try:
        value = int(
            getattr(
                settings,
                "SCITEX_HUB_ASSISTANT_LINT_FEEDBACK_LINES",
                DEFAULT_FEEDBACK_LINES,
            )
        )
    except (TypeError, ValueError):
        return DEFAULT_FEEDBACK_LINES
    return value if value > 0 else DEFAULT_FEEDBACK_LINES


def code_files(changed) -> list[str]:
    """The changed paths that are linted (:data:`LINTED_SUFFIXES`)."""
    return [p for p in changed if str(p).endswith(LINTED_SUFFIXES)]


def lint_command(paths: list[str], dirs: list[str], timeout: int) -> list[str]:
    """The argv that lints *paths* in the project (the first of *dirs* that exists)."""
    command = ["python", "-I", "-c", LINT_SOURCE, "--timeout", str(timeout)]
    command += ["--severity", REPORTED_SEVERITY]
    for directory in dirs:
        command += ["--cd", directory]
    return command + list(paths)


def parse_lint(result: dict) -> LintReport:
    """The report in a runner result: its last marked line, else why there is none."""
    stdout = str(result.get("stdout") or "")
    lines = [line for line in stdout.splitlines() if LINT_MARK in line]
    if not lines:
        tail = (stdout.strip() or str(result.get("stderr") or "").strip())[-300:]
        return LintReport(error=f"the lint gave no result ({tail or 'no output'})")
    try:
        doc = json.loads(lines[-1].split(LINT_MARK, 1)[1])
    except ValueError:
        return LintReport(error="the lint's result could not be read")
    if doc.get("error"):
        return LintReport(error=str(doc["error"]))
    files = doc.get("files")
    return LintReport(files=files if isinstance(files, dict) else {})


def linter_for(parts):
    """The ``workspace_lint`` of a container tool run by *parts* (a ``Container``)."""

    def lint(ctx, paths: list[str]) -> LintReport:
        from apps.workspace.console_app.services.user_workspace import (
            WorkspaceUnavailable,
        )

        from .container_run import _default_project_root, run_where_tools_run

        root = (parts.project_root or _default_project_root)(ctx.project)
        if root is None:
            return LintReport(error="the project has no folder here")
        try:
            result = run_where_tools_run(
                ctx,
                parts,
                Path(root),
                lambda dirs, timeout: lint_command(paths, dirs, timeout),
                timeout=LINT_TIMEOUT_SECONDS,
            )
        except WorkspaceUnavailable as exc:
            return LintReport(error=exc.message)
        return parse_lint(result)

    return lint


def model_lines(report: LintReport) -> list[str]:
    """What the model reads after the tool's result ([] = clean)."""
    if report.error:
        return [f"SciTeX lint could not run where the tool ran: {report.error}."]
    found = report.findings
    if not found:
        return []
    most = feedback_lines()
    shown = found[:most]
    if len(found) > most:
        shown.append(f"... and {len(found) - most} more findings")
    return [
        "SciTeX lint (scitex-dev linter validate-files) of the code you wrote; "
        "fix it the SciTeX way before you finish:",
        *shown,
    ]


def lint_step(action, ctx, result) -> None:
    """Lint the code *action* wrote where it ran; annotate *result* (step_runner)."""
    paths = code_files(c.path for c in result.changed if c.event != "delete")
    if action.workspace_lint is None or not result.ok or not paths:
        return
    try:
        report = action.workspace_lint(ctx, paths)
    except Exception as exc:  # noqa: BLE001 - said to the model, never skipped
        report = LintReport(error=f"{type(exc).__name__}: {exc}"[:300])
    if report.error:
        # The model reads it too, but it cannot repair an image.
        logger.error(
            "The code the assistant wrote was NOT checked in the Workspace: %s",
            report.error,
        )
    # LINT_SOURCE keys its findings by exactly the paths it was given.
    result.lint = report
    lines = model_lines(report)
    if lines:
        result.data = {**result.data, "scitex_lint": lines}


# EOF
