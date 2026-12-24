"""Writer actions the Hub assistant runs for the user (see docs/development/assistant-actions.md).

``writer_compile_pdf`` runs Writer's own full-compile endpoint as the user who
asked, so the compile quota, sandbox and project access are exactly those of
the Compile button, then waits for the job and reports the outcome.
"""

from __future__ import annotations

import time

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


def _first_error(result: dict) -> str:
    text = str(result.get("error") or result.get("message") or "")
    return " ".join(text.split())[:300]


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
    return outcome(job, doc_type, ctx.project_ref)


def outcome(job: dict, doc_type: str, project_ref: str) -> ActionResult:
    """What the assistant says about a compile job: done only with a PDF."""
    state = job.get("status", "unknown")
    result = job.get("result") or {}
    pdf = result.get("output_pdf") or ""
    if state == "completed" and pdf:
        return ActionResult(
            {
                "ok": True,
                "project": project_ref,
                "doc_type": doc_type,
                "pdf": pdf,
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
            "error": _first_error(result) or "The compile made no PDF.",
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
