"""Writer actions the Hub assistant runs for the user (see docs/development/assistant-actions.md).

``writer_compile_pdf`` runs Writer's own full-compile endpoint as the user who
asked, so the compile quota, sandbox and project access are exactly those of
the Compile button, then waits for the job and reports the outcome.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    ActionResult,
    AssistantAction,
    call_view,
)

#: How long the assistant waits for a compile before reporting it as running.
WAIT_SECONDS = 240
POLL_SECONDS = 2
DOC_TYPES = ("manuscript", "supplementary", "revision")


#: Colours and other terminal codes in the engine's output.
_TERMINAL = re.compile(r"\x1b\[[0-9;]*m")
#: The first line of an output that says what went wrong: LaTeX's own ("! ..."),
#: then the engine's.
_LATEX_ERROR = re.compile(r"^! *(.+)$", re.MULTILINE)
_ENGINE_ERROR = re.compile(
    r"^.*\b(?:unknown option|error|not found|no such file|failed)\b.*$",
    re.IGNORECASE | re.MULTILINE,
)


def _first_error(result: dict, log: list | None = None) -> str:
    """The first real error in one line; from the output when none is stated."""
    text = str(result.get("error") or "")
    if not text.strip():
        output = "\n".join(
            [str(result.get("stdout") or ""), str(result.get("stderr") or "")]
            + [str(line) for line in log or []]
        )
        output = _TERMINAL.sub("", output)
        found = _LATEX_ERROR.search(output) or _ENGINE_ERROR.search(output)
        text = found[found.re.groups] if found else ""
    return " ".join(text.split())[:300]


def _pdf_state(project) -> tuple[Path | None, float]:
    """The manuscript's PDF as it stands now, and when it was written (0: none)."""
    from apps.infra.project_app.services.file_changes import project_root
    from apps.infra.project_app.services.writer_workspace_layout import (
        get_compiled_pdf_path,
    )

    root = project_root(project)
    if root is None:
        return None, 0.0
    pdf = Path(get_compiled_pdf_path(root))
    try:
        return pdf, pdf.stat().st_mtime if pdf.stat().st_size else 0.0
    except OSError:
        return pdf, 0.0


def compile_pdf(ctx: ActionContext, arguments: dict) -> ActionResult:
    from apps.workspace.writer_app.views.editor.api.compilation import (
        COMPILATION_JOBS,
        compile_full_view,
    )

    doc_type = arguments.get("doc_type") or "manuscript"
    if doc_type not in DOC_TYPES:
        return ActionResult(
            {"ok": False, "error": f"doc_type must be one of {DOC_TYPES}"}
        )
    _pdf, before = _pdf_state(ctx.project)
    status, started = call_view(
        ctx,
        compile_full_view,
        method="POST",
        body={"doc_type": doc_type},
        project_id=ctx.project.id,
    )
    job_id = started.get("job_id")
    if status != 200 or not job_id:
        return ActionResult(
            {
                "ok": False,
                "error": started.get("error") or "Writer refused the compile.",
            }
        )
    deadline = time.monotonic() + WAIT_SECONDS
    job = COMPILATION_JOBS.get(job_id, {})
    while job.get("status") in ("pending", "running") and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        job = COMPILATION_JOBS.get(job_id, {})
    state = job.get("status", "unknown")
    result = job.get("result") or {}
    # "Completed" says that the engine ended, not that it wrote a PDF: with an
    # option it did not know it printed its help and ended well (2026-12-24).
    made = bool(result.get("output_pdf"))
    if doc_type == "manuscript":
        made = made and _pdf_state(ctx.project)[1] > before
    if state == "completed" and not made:
        return ActionResult(
            {
                "ok": False,
                "doc_type": doc_type,
                "error": _first_error(result, job.get("log"))
                or "The compile ended without writing a PDF.",
            }
        )
    if state == "completed":
        return ActionResult(
            {
                "ok": True,
                "project": ctx.project_ref,
                "doc_type": doc_type,
                "pdf": result.get("output_pdf") or "",
                "next": "live_paper_open shows this PDF with its claims.",
            }
        )
    if state in ("pending", "running"):
        return ActionResult(
            {
                "ok": False,
                "status": "still running",
                "doc_type": doc_type,
                "note": "The compile continues; Writer shows it when it finishes.",
            }
        )
    return ActionResult(
        {
            "ok": False,
            "doc_type": doc_type,
            "error": _first_error(result, job.get("log")) or "The compile failed.",
        }
    )


ACTIONS = [
    AssistantAction(
        name="writer_compile_pdf",
        app="Writer",
        title="Compile the manuscript to PDF",
        description=(
            "Builds the PDF of the selected project's manuscript from its LaTeX "
            "source and waits for the result (up to a few minutes)."
        ),
        parameters={
            "type": "object",
            "properties": {
                "doc_type": {
                    "type": "string",
                    "enum": list(DOC_TYPES),
                    "description": "Which document to build; usually manuscript.",
                }
            },
            "required": [],
        },
        run=compile_pdf,
    ),
]


# EOF
