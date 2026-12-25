#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The background worker behind ``POST /compile_full/``.

Extracted from ``compilation.py`` (which re-exports every name here, so
existing imports are unaffected) because the full-compile job is a
distinct responsibility from the HTTP views around it, and because that
module was 505 lines against a 512-line ceiling.

Three production defects live in this file's history:

1. **The script path was assembled by hand.** ``script_map`` hardcoded
   ``scripts/shell/compile_manuscript.sh`` and the runner exec'd
   ``bash /workspace/<that>``. But the apptainer runner binds the
   PROJECT ROOT as ``/workspace`` while scitex-writer vendors its
   scripts INSIDE the Writer workspace. The path was one segment too
   high, so every full compilation on scitex.ai returned::

       returncode 127
       /usr/bin/bash: /workspace/scripts/shell/compile_manuscript.sh:
       No such file or directory

   (measured on live prod 2026-08-17). The bind stays at the project
   root deliberately -- the compile script resolves its own
   ``PROJECT_ROOT`` from ``$(dirname $0)/../..``, i.e. the workspace, so
   it does not need to BE ``/workspace``; and binding the project root
   keeps project-level ``figures/`` and ``data/`` reachable. Only the
   path was wrong, and it now comes from the LEAF PACKAGE. Since
   scitex-writer 2.49 the script is not in the project at all: the
   installed package IS the engine, so the sandbox runs the script of
   ITS scitex-writer against the bound workspace (see ``_RUN_ENGINE``).
   Hub does not know the layout and must not learn it again.

2. **The compiled PDF was looked for at the wrong root.** The same
   off-by-one, one directory further on: ``config_manuscript.yaml`` pins
   ``paths.compiled_pdf: ./01_manuscript/manuscript.pdf`` relative to
   the WORKSPACE (which the script resolves as its own PROJECT_ROOT),
   while this module looked under ``project_dir/``. Fixing only the
   script path would therefore have produced a green compile reporting
   NO PDF FOUND.

3. **Failures carried no stated reason.** ``final_result`` was built
   with no ``error`` key at all, while the front-end reads
   ``data.result?.error || "Compilation failed"``
   (compilation-queue.ts). So the headline was always the generic
   fallback and the real cause sat in the log body. It now runs through
   the same :func:`_ensure_error_and_log` precedence the preview path
   uses, so preview and full behave identically.

4. **"Completed" without a PDF.** The command carried ``--color-mode``, an
   option no compile script has. The script answered with its help and exit
   code 0, no LaTeX ran, and the job was "completed". Now a script gets only
   options it knows (:data:`SCRIPT_FLAGS`), and only a NEW PDF completes a job.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from scitex_writer.workspace_layout import compile_script_relpath, workspace_dir

from apps.infra.project_app.services import project_work
from apps.infra.project_app.services.agent_environment import (
    image_label,
    project_image,
)
from apps.infra.project_app.services.writer_workspace_layout import (
    get_compiled_pdf_path,
)
from apps.workspace.console_app.services.apptainer_runner import (
    run_in_user_allocation,
)
from apps.workspace.console_app.services.user_workspace import run_for_project
from apps.workspace.console_app.services.workspace_owner import owner_name
from apps.workspace.writer_app.services.writer import slot_compile
from apps.workspace.writer_app.services.writer.compile_error import (
    _ensure_error_and_log,
)

logger = logging.getLogger(__name__)

# In-memory compilation job storage
# Format: {job_id: {'status': str, 'progress': int, 'step': str, 'log': list, 'result': dict}}
COMPILATION_JOBS = {}

# The default ``root`` of :func:`container_workspace` / :func:`build_inner_cmd`
# when a caller gives none (their tests run the script against a real folder
# by replacing it). A compile itself always runs in the owner's SciTeX
# Workspace, which sees the project at ``/home/<owner>/proj/<slug>``
# (``apptainer_runner.container_project_root``) and passes that root.
CONTAINER_PROJECT_ROOT = "/workspace"


def _resolve_project_dir(project):
    """The host folder of ``project``: its OWN folder, never the requester's.

    A collaborator with edit rights compiles the owner's project. This used
    to look under the REQUESTING user's folder, so a collaborator got
    "Project directory not found", or compiled their own project that
    happened to share the slug. The Hub's one answer to "where is this
    project on this host" is :func:`project_root` (owner- or org-based);
    the ``MEDIA_ROOT`` layout stays as a fallback, keyed on the owner too.
    """
    from django.conf import settings

    from apps.infra.project_app.services.file_changes import project_root

    root = project_root(project)
    if root is not None and root.is_dir():
        return root

    legacy = (
        Path(settings.MEDIA_ROOT)
        / "users"
        / str(project.owner_id)
        / "proj"
        / project.slug
    )
    if legacy.is_dir():
        return legacy

    return None


class CompileScriptMissing(FileNotFoundError):
    """The project has no Writer workspace to compile.

    Its own class so a caller can tell "the workspace was never
    initialised" apart from "the project directory is gone".
    """


# scitex-writer >= 2.49 ships its compile ENGINE in the installed package and
# no longer copies it into projects (scitex-writer #559), so a workspace
# created by 2.49+ carries no ``scripts/shell/compile_<doc>.sh``. The sandbox
# already needs ``scitex_writer`` importable (the engine's figure/table steps
# run ``python3 -m scitex_writer``), so the script is taken from THAT install,
# pointed at the workspace through ``SCITEX_WRITER_PROJECT_ROOT``. A sandbox
# whose scitex-writer predates 2.49 has no ``engine_root``; it can only run
# the copy an older workspace carries, and says so on stderr. Neither: exit
# 127 with a message that names the fix, not bash's bare "No such file".
_RUN_ENGINE = r"""
tail="$1"; ws="$2"; shift 2
py="${SCITEX_WRITER_PYTHON:-python3}"
export SCITEX_WRITER_PROJECT_ROOT="$ws" PROJECT_ROOT="$ws"
export SCITEX_WRITER_LOG_DIR="$ws/logs"
mkdir -p "$SCITEX_WRITER_LOG_DIR"
engine="$("$py" -c 'from scitex_writer.workspace_layout import engine_root; print(engine_root())' 2>/dev/null)"
if [ -n "$engine" ] && [ -f "$engine/$tail" ]; then
    exec bash "$engine/$tail" "$@"
fi
if [ -f "$ws/$tail" ]; then
    echo "scitex-writer in this sandbox predates 2.49 (no installed compile engine); running the workspace's own copy $ws/$tail" >&2
    exec bash "$ws/$tail" "$@"
fi
echo "No scitex-writer compile engine: the sandbox's scitex-writer ($py) has none (2.49+ ships it in the package) and the workspace $ws carries no $tail. Fix: pip install -U scitex-writer in the sandbox image." >&2
exit 127
"""


def resolve_compile_script(project_dir, doc_type: str) -> Path:
    """The engine script for ``doc_type``, relative to the engine root.

    Hub no longer composes a path inside the project: since scitex-writer
    2.49 the script lives in the INSTALLED package (inside the sandbox), not
    in the workspace. What hub can and must check on the host is that the
    project has a Writer workspace at all, because compiling a project root
    without one is what produced 'bash: ...: No such file or directory'
    (rc 127) for every user on scitex.ai -- a message that named the symptom
    and hid the root it came from.

    Raises
    ------
    ValueError
        Propagated from the leaf package for an unknown ``doc_type``; it
        names the valid set (no silent fall-back to manuscript).
    CompileScriptMissing
        When ``project_dir`` has no Writer workspace.
    """
    project_dir = Path(project_dir)
    relpath = compile_script_relpath(doc_type)
    workspace = workspace_dir(project_dir)
    if not workspace.is_dir():
        raise CompileScriptMissing(
            f"Writer workspace not found: {workspace} (doc_type={doc_type!r}, "
            f"project root={project_dir}). Either the Writer workspace under "
            "that root was never initialised (scitex_writer.ensure_workspace), "
            "or the project root is not the one you think it is."
        )
    return relpath


def container_workspace(project_dir, root: str = CONTAINER_PROJECT_ROOT) -> str:
    """The Writer workspace as seen from inside the sandbox.

    ``root`` is where the sandbox sees ``project_dir``: the owner's
    Workspace has it at ``/home/<owner>/proj/<slug>``. The workspace tail comes from
    scitex-writer, so the layout knowledge stays in the leaf package.
    """
    relpath = workspace_dir(Path(project_dir)).relative_to(Path(project_dir))
    return f"{root}/{relpath.as_posix()}"


_COMMON_FLAGS = {
    "no_figs": "--no-figs",
    "quiet": "--quiet",
    "verbose": "--verbose",
    "dark_mode": "--dark-mode",
}
_ALL_FLAGS = {
    **_COMMON_FLAGS,
    "ppt2tif": "--ppt2tif",
    "crop_tif": "--crop-tif",
    "force": "--force",
}
#: The options each of scitex-writer's compile scripts has, of those the
#: compile endpoint takes. An unknown one stops the script before LaTeX.
SCRIPT_FLAGS = {
    "manuscript": _ALL_FLAGS,
    "supplementary": _ALL_FLAGS,
    "revision": _COMMON_FLAGS,
}


def script_flags(doc_type: str, comp_options: dict) -> tuple:
    """``(flags, names of asked options the script does not have)``.

    ``color_mode`` ``dark`` is the scripts' ``--dark-mode``; light is what they
    do without an option.
    """
    known = SCRIPT_FLAGS[doc_type]
    asked = {name for name, value in comp_options.items() if value}
    asked.discard("color_mode")
    if comp_options.get("color_mode") == "dark":
        asked.add("dark_mode")
    flags = [flag for name, flag in known.items() if name in asked]
    return flags, sorted(asked - set(known))


def build_inner_cmd(
    project_dir, doc_type: str, comp_options: dict, root: str = CONTAINER_PROJECT_ROOT
) -> list:
    """The argv run inside the sandbox: the installed engine's compile script.

    ``bash -c <_RUN_ENGINE> scitex-writer-engine <script tail> <workspace>
    <flags...>``, the workspace under ``root`` (:func:`container_workspace`). Split out from :func:`run_compilation_async` so it can be
    asserted -- and executed -- against a real on-disk workspace without a
    Django request, a database, or an apptainer runtime.
    """
    relpath = resolve_compile_script(project_dir, doc_type)

    flags, _ = script_flags(doc_type, comp_options)

    return [
        "bash",
        "-c",
        _RUN_ENGINE,
        "scitex-writer-engine",
        relpath.as_posix(),
        container_workspace(project_dir, root),
    ] + flags


#: A run that ended without an error and without a PDF is a failure.
NO_PDF = "The compile ended, but it made no PDF. The log shows what it did."


def build_final_result(result: dict, pdf_url) -> dict:
    """Shape a runner result for the polling endpoint, reason included.

    Without a ``pdf_url`` the result is a failure, whatever the exit code.

    ``_ensure_error_and_log`` is the SAME function the preview path
    calls, so a full-compile failure now reaches the user with the same
    precedence a preview failure does: the engine's first ``! ...`` line,
    else a collected error, else the exit-code message. Before this, a
    full-compile failure had no ``error`` key at all.
    """
    returncode = result.get("returncode")
    final_result = _ensure_error_and_log(
        {
            "success": result.get("success", False),
            "stdout": result.get("stdout"),
            "stderr": result.get("stderr"),
            "returncode": returncode,
            "message": f"Full compilation failed with exit code {returncode}",
            # Set when the Workspace was stopped under the compile.
            "error": result.get("error"),
        }
    )
    if final_result["success"] and not pdf_url:
        final_result["success"] = False
        final_result["error"] = NO_PDF
    final_result["output_pdf"] = pdf_url
    final_result["pdf_path"] = pdf_url
    return final_result


#: What each document's script writes, below the Writer workspace.
OTHER_PDFS = {
    "supplementary": "02_supplementary/supplementary.pdf",
    "revision": "03_revision/revision.pdf",
}


def pdf_state(pdf):
    """What tells one build of *pdf* from the next; ``None`` without a file.

    Asked of the opened file: a Workspace may write it from another host, and
    only opening it is sure to show the latest one here.
    """
    if pdf is None:
        return None
    with open(pdf, "rb") as handle:
        info = os.fstat(handle.fileno())
    return str(pdf), info.st_mtime_ns, info.st_size


def locate_compiled_pdf(project_dir, doc_type="manuscript"):
    """The PDF of ``doc_type``, or ``None``.

    The workspace location comes first because that is where the script
    writes (see defect 2 in the module docstring). The two project-root
    spellings stay as fallbacks for pre-workspace projects.
    """
    project_dir = Path(project_dir)
    if doc_type in OTHER_PDFS:
        pdf = workspace_dir(project_dir) / OTHER_PDFS[doc_type]
        return pdf if pdf.is_file() else None
    candidates = [
        get_compiled_pdf_path(project_dir),
        project_dir / "01_manuscript" / "manuscript.pdf",
        project_dir / "manuscript.pdf",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def run_compilation_async(
    job_id,
    project_id,
    doc_type,
    timeout,
    user_id,
    comp_options=None,
    *,
    runner=run_in_user_allocation,
    workspace=None,
    leaf=None,
):
    """Run compilation in background thread — outside the web process.

    A server that names compile slots gives the paper to one of them
    (``slot_compile.compile_in_slot``; *leaf* is its test seam), like the
    Writer editor and the tool servers. Otherwise:

    The project is compiled in its own folder (:func:`_resolve_project_dir`),
    where its tools run (``user_workspace.run_for_project``): ONLY in the
    SciTeX Workspace of the project's owner (the user's own; for a
    collaborator, the owner's; for an organisation's project, the
    organisation's), after the permission check, on the project's image,
    started first when stopped and billed to the owner (the log says
    "Starting SciTeX Workspace…" or "Starting <org>'s SciTeX Workspace…").
    When that cannot happen (no access, a remote project, a start that fails,
    times out or the owner's plan refuses, a Workspace on another image or
    without an image record, a pinned version no longer kept), the compile
    fails with that reason (``WorkspaceUnavailable``) and nothing else runs.
    The command is a function of the project's root in the container
    (``apptainer_runner.container_project_root``):
    ``/home/<owner>/proj/<slug>/...``. ``runner`` has
    ``run_in_user_allocation``'s signature and ``workspace``
    ``user_workspace.ensure_workspace``'s (replaceable in tests).

    The image is the project's (``agent_environment.project_image``: the
    version recorded at its creation), named in the log's first line
    ("Image: <id> (pinned)").
    """
    try:
        from django.contrib.auth import get_user_model

        from apps.infra.project_app.models import Project

        User = get_user_model()
        project = Project.objects.get(id=project_id)
        user = User.objects.get(id=user_id)

        comp_options = comp_options or {}

        if project.project_type != "local":
            # A remote project's mount is on this host only (no Workspace has it).
            from apps.workspace.console_app.services.workspace_owner import (
                remote_unavailable,
            )

            raise remote_unavailable()

        # Resolve host project directory
        project_dir = _resolve_project_dir(project)
        if not project_dir or not project_dir.is_dir():
            raise FileNotFoundError(
                f"Project directory not found for {project.owner.username}/{project.slug}"
            )

        # Callbacks
        def on_log(message):
            if job_id in COMPILATION_JOBS:
                COMPILATION_JOBS[job_id]["log"].append(message)
            logger.debug("[Compilation %s] %s", job_id, message)

        if job_id in COMPILATION_JOBS:
            COMPILATION_JOBS[job_id]["status"] = "running"
            COMPILATION_JOBS[job_id]["step"] = "Starting compilation in sandbox..."

        # Fail on a missing workspace here, before any runner is involved.
        resolve_compile_script(project_dir, doc_type)

        def inner_cmd(root):
            return build_inner_cmd(project_dir, doc_type, comp_options, root)

        def on_progress(label):
            on_log(label)
            if job_id in COMPILATION_JOBS:
                COMPILATION_JOBS[job_id]["step"] = label

        _, unknown = script_flags(doc_type, comp_options)
        if unknown:
            on_log(f"Not available for the {doc_type}: {', '.join(unknown)}")
        # The PDF of an earlier compile does not make this one a success.
        earlier = pdf_state(locate_compiled_pdf(project_dir, doc_type))

        if slot_compile.slots_are_named():
            on_progress("Making the PDF in a separate container...")
            result = slot_compile.compile_in_slot(
                user,
                project,
                project_dir,
                doc_type,
                comp_options,
                timeout=timeout,
                leaf=leaf,
            )
            on_log("\n".join(filter(None, (result["stdout"], result["stderr"]))))
        else:
            image = project_image(project_dir, username=owner_name(project))
            on_log(f"Image: {image_label(image)}")
            with project_work.working(project):
                result = run_for_project(
                    user,
                    project,
                    project_dir,
                    inner_cmd,
                    image=image,
                    timeout=timeout,
                    log_callback=on_log,
                    on_progress=on_progress,
                    runner=runner,
                    workspace=workspace,
                )
        on_log(f"Ran: {result['ran_on']}")

        logger.info("[CompileFullAPI %s] Result: success=%s", job_id, result["success"])

        pdf_url = None
        if result["success"]:
            candidate = locate_compiled_pdf(project_dir, doc_type)
            if candidate is not None and pdf_state(candidate) != earlier:
                pdf_url = f"/apps/writer/api/project/{project_id}/pdf/{candidate.name}"

        final_result = build_final_result(result, pdf_url)
        final_result["ran_on"] = result["ran_on"]

        if final_result["success"]:
            # Funnel analytics: the account's FIRST successful compile only.
            # Best effort and non-raising by contract.
            from apps.infra.accounts_app.umami_events import record_first_compile

            record_first_compile(user, kind=doc_type)

        if job_id in COMPILATION_JOBS:
            COMPILATION_JOBS[job_id]["status"] = (
                "completed" if final_result["success"] else "failed"
            )
            COMPILATION_JOBS[job_id]["progress"] = 100
            COMPILATION_JOBS[job_id]["step"] = (
                "Complete!" if final_result["success"] else "Failed"
            )
            COMPILATION_JOBS[job_id]["result"] = final_result

    except Exception as e:
        logger.error("[CompileFullAPI %s] Error: %s", job_id, e, exc_info=True)
        if job_id in COMPILATION_JOBS:
            COMPILATION_JOBS[job_id]["status"] = "failed"
            COMPILATION_JOBS[job_id]["step"] = "Error"
            COMPILATION_JOBS[job_id]["log"].append(f"[ERROR] {str(e)}")
            COMPILATION_JOBS[job_id]["result"] = {
                "success": False,
                "error": str(e),
                "log": str(e),
            }


# EOF
