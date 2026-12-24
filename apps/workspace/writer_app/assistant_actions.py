"""Writer actions the Hub assistant runs for the user (see docs/development/assistant-actions.md).

``writer_compile_pdf`` runs Writer's own full-compile endpoint as the user who
asked, so the compile quota, sandbox and project access are exactly those of
the Compile button, then waits for the job and reports the outcome.
"""

from __future__ import annotations

import os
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
    """The first real error in one line; from the output when none is stated, or
    when the stated one says only that there is no PDF."""
    stated = str(result.get("error") or "")
    text = "" if "made no PDF" in stated else stated
    if not text.strip():
        output = "\n".join(
            [str(result.get("stdout") or ""), str(result.get("stderr") or "")]
            + [str(line) for line in log or []]
        )
        output = _TERMINAL.sub("", output)
        found = _LATEX_ERROR.search(output) or _ENGINE_ERROR.search(output)
        text = found[found.re.groups] if found else stated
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
        # Opened: the Workspace may write it from another host, and only opening
        # it is sure to show the latest one here.
        with open(pdf, "rb") as handle:
            info = os.fstat(handle.fileno())
        return pdf, info.st_mtime if info.st_size else 0.0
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
    # The job is completed by a new PDF only. Looked at once more here, for the
    # person's text as it is now: he may have changed it on the way.
    made = doc_type != "manuscript" or _is_new(ctx.project, before)
    return outcome(job, doc_type, ctx.project_ref, made=made)


def outcome(
    job: dict, doc_type: str, project_ref: str, *, made: bool = True
) -> ActionResult:
    """What the assistant says about a compile job: done only with a PDF."""
    result = job.get("result") or {}
    told = _outcome(
        job.get("status", "unknown"),
        result,
        job.get("log"),
        made=made and bool(result.get("output_pdf")),
    )
    if told["ok"]:
        told["project"] = project_ref
    return ActionResult({**told, "doc_type": doc_type})


def _is_new(project, before: float) -> bool:
    """Whether the PDF holds the text as it is: written by this compile, or not
    older than any part of the manuscript (nothing had changed)."""
    pdf, written = _pdf_state(project)
    if pdf is None or not written:
        return False
    if written > before:
        return True
    parts = (pdf.parent / "contents").rglob("*")
    return written >= max((p.stat().st_mtime for p in parts if p.is_file()), default=0)


def _outcome(state: str, result: dict, log: list | None, *, made: bool) -> dict:
    """What the assistant is told of a compile that ended as *state*.

    "Completed" says that the engine ended, not that it wrote a PDF: with an
    option it did not know it printed its help and ended well (2026-12-24, "PDF ·
    done" over no PDF). *made* says whether the PDF is really there.
    """
    if state == "completed" and made:
        return {
            "ok": True,
            "pdf": result.get("output_pdf") or "",
            "next": "live_paper_open shows this PDF with its claims.",
        }
    if state in ("pending", "running"):
        return {
            "ok": False,
            "status": "still running",
            "note": "The compile continues; Writer shows it when it finishes.",
        }
    return {"ok": False, "error": _first_error(result, log) or "The compile made no PDF."}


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
