#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Full compilation must find its script, and say why when it fails.

Measured on live scitex.ai 2026-08-17. Preview compiled fine — HTTP 200,
a real PDF written and fetchable — so the TeX toolchain and the sandbox
were healthy. Full compilation returned, for every user::

    POST .../compile_full/            -> 200 {"job_id": ...}
    GET  .../compilation/status/<id>/ ->
      {"status":"failed",
       "result":{"success":false,"returncode":127},
       "log":"/usr/bin/bash: /workspace/scripts/shell/compile_manuscript.sh:
              No such file or directory"}

Three separate defects, one symptom:

1. ``run_compilation_async`` hardcoded the script path and exec'd
   ``bash /workspace/<that>``, while the apptainer runner binds the
   PROJECT ROOT as ``/workspace`` and the scripts are vendored inside the
   Writer workspace. One segment too high — rc 127.
2. The compiled PDF was looked for under the project root while the
   script writes it inside the workspace, so fixing only (1) would have
   produced a green compile reporting NO PDF FOUND.
3. ``final_result`` was built with no ``error`` key at all, while
   ``compilation-queue.ts::handleFailed`` reads
   ``data.result?.error || "Compilation failed"``. So even once the
   script is found, a real failure would still announce itself with a
   generic four-word string.

These tests assert at the level that failed: the argv actually handed to
the sandbox, and the dict actually handed to the poller. No HTTP, no DB,
no apptainer — those were all working. The workspaces are REAL
directories laid out with the leaf package's own paths, so nothing here
is a fake that could agree with a wrong answer.

Every expected path is COMPUTED from ``scitex_writer.workspace_layout``.
Re-typing the segments to check the segments would pass forever.

Since scitex-writer 2.49 the compile engine is the INSTALLED package and a
workspace carries no scripts, so the sandbox runs its own scitex-writer's
script against the bound workspace. The engine-resolution argv is executed
here with real bash, on all three branches.
"""

import subprocess
from pathlib import Path

import pytest
from scitex_writer.workspace_layout import compile_script_relpath, workspace_dir

from apps.workspace.writer_app.views.editor.api.compilation_full_job import (
    CONTAINER_PROJECT_ROOT,
    CompileScriptMissing,
    build_final_result,
    build_inner_cmd,
    locate_compiled_pdf,
    resolve_compile_script,
)

# The literal argv the sandbox received in production, from the log above.
BROKEN_PROD_ARGV = "/workspace/scripts/shell/compile_manuscript.sh"

# The runner's shape on the measured failure (apptainer_runner merges the
# child's stderr into stdout, which is why the bash message arrived there).
PROD_RC127 = {
    "success": False,
    "returncode": 127,
    "stdout": (
        "/usr/bin/bash: /workspace/scripts/shell/compile_manuscript.sh: "
        "No such file or directory"
    ),
    "stderr": "",
}

# A genuine TeX failure, so the shared precedence is exercised on the
# case it was written for.
PROD_TEX_FAILURE = {
    "success": False,
    "returncode": 12,
    "stdout": (
        "This is pdfTeX, Version 3.141592653\n"
        "! LaTeX Error: Unicode character 」 (U+300D)\n"
        "                not set up for use with LaTeX.\n"
        "\n"
        "! ==> Fatal error occurred, no output PDF file produced!\n"
    ),
    "stderr": "",
}


def _real_workspace(project_root: Path) -> Path:
    """A Writer workspace as scitex-writer 2.49+ creates it: no engine inside."""
    workspace_dir(project_root).mkdir(parents=True, exist_ok=True)
    return project_root


def _vendored_script(project_root: Path, doc_type: str, body: str) -> Path:
    """The engine copy a workspace created before 2.49 still carries."""
    script = workspace_dir(project_root) / compile_script_relpath(doc_type)
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("#!/bin/bash\n" + body + "\n", encoding="utf-8")
    return script


def _fake_python(tmp_path: Path, prints: str) -> Path:
    """A stand-in interpreter that answers the engine_root() probe."""
    exe = tmp_path / "bin" / "python-stub"
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text(f"#!/bin/sh\necho '{prints}'\n", encoding="utf-8")
    exe.chmod(0o755)
    return exe


def _run_on_host(
    argv: list, project_root: Path, python: Path
) -> subprocess.CompletedProcess:
    """Execute the sandbox argv with ``/workspace`` mapped to the real root."""
    argv = list(argv)
    argv[5] = argv[5].replace(CONTAINER_PROJECT_ROOT, str(project_root), 1)
    env = {"PATH": "/usr/bin:/bin", "SCITEX_WRITER_PYTHON": str(python)}
    return subprocess.run(argv, capture_output=True, text=True, env=env, timeout=30)


@pytest.fixture
def project_root(tmp_path: Path) -> Path:
    return _real_workspace(tmp_path / "proj")


class TestTheSandboxRunsTheInstalledEngine:
    """scitex-writer 2.49+: the engine is the installed package, not the project."""

    def test_the_command_names_the_engine_script_the_library_names(
        self, project_root: Path
    ):
        # Arrange: expectation derived from the leaf package, not re-typed.
        expected = compile_script_relpath("manuscript").as_posix()
        # Act
        argv = build_inner_cmd(project_root, "manuscript", {})
        # Assert
        assert argv[4] == expected

    def test_the_command_points_the_engine_at_the_bound_workspace(
        self, project_root: Path
    ):
        # Arrange
        relpath = workspace_dir(project_root).relative_to(project_root)
        expected = f"{CONTAINER_PROJECT_ROOT}/{relpath.as_posix()}"
        # Act
        argv = build_inner_cmd(project_root, "manuscript", {})
        # Assert
        assert argv[5] == expected

    def test_the_command_is_not_the_path_that_returned_127(self, project_root: Path):
        # Arrange: the exact string prod's bash could not find.
        forbidden = BROKEN_PROD_ARGV
        # Act
        argv = build_inner_cmd(project_root, "manuscript", {})
        # Assert
        assert forbidden not in argv

    def test_the_flags_still_follow_the_script(self, project_root: Path):
        # Arrange
        options = {"no_figs": True, "color_mode": "dark"}
        # Act
        argv = build_inner_cmd(project_root, "manuscript", options)
        # Assert
        assert argv[6:] == ["--no-figs", "--color-mode", "dark"]

    def test_the_installed_engine_runs_when_the_sandbox_has_one(
        self, project_root: Path, tmp_path: Path
    ):
        # Arrange: an engine root holding the script, as engine_root() reports.
        engine = tmp_path / "site-packages" / "scitex_writer"
        script = engine / compile_script_relpath("manuscript")
        script.parent.mkdir(parents=True)
        script.write_text(
            '#!/bin/bash\necho "engine for $SCITEX_WRITER_PROJECT_ROOT $*"\n'
        )
        argv = build_inner_cmd(project_root, "manuscript", {"no_figs": True})
        # Act
        proc = _run_on_host(argv, project_root, _fake_python(tmp_path, str(engine)))
        # Assert
        assert proc.stdout.strip() == (
            f"engine for {workspace_dir(project_root)} --no-figs --color-mode light"
        )

    def test_the_installed_engine_wins_over_a_vendored_copy(
        self, project_root: Path, tmp_path: Path
    ):
        # Arrange
        engine = tmp_path / "site-packages" / "scitex_writer"
        script = engine / compile_script_relpath("manuscript")
        script.parent.mkdir(parents=True)
        script.write_text("#!/bin/bash\necho installed\n")
        _vendored_script(project_root, "manuscript", "echo vendored")
        argv = build_inner_cmd(project_root, "manuscript", {})
        # Act
        proc = _run_on_host(argv, project_root, _fake_python(tmp_path, str(engine)))
        # Assert
        assert proc.stdout.strip() == "installed"

    def test_a_pre_2_49_sandbox_runs_the_workspace_copy_and_says_so(
        self, project_root: Path, tmp_path: Path
    ):
        # Arrange: the probe prints nothing (no engine_root before 2.49).
        _vendored_script(project_root, "manuscript", "echo vendored")
        argv = build_inner_cmd(project_root, "manuscript", {})
        # Act
        proc = _run_on_host(argv, project_root, _fake_python(tmp_path, ""))
        # Assert
        assert (proc.stdout.strip(), "predates 2.49" in proc.stderr) == (
            "vendored",
            True,
        )

    def test_no_engine_anywhere_fails_with_the_fix(
        self, project_root: Path, tmp_path: Path
    ):
        # Arrange
        argv = build_inner_cmd(project_root, "manuscript", {})
        # Act
        proc = _run_on_host(argv, project_root, _fake_python(tmp_path, ""))
        # Assert
        assert (proc.returncode, "pip install -U scitex-writer" in proc.stderr) == (
            127,
            True,
        )


class TestAMissingWorkspaceFailsLoudly:
    """Hub must not hand ``bash: ...: No such file or directory`` to a user."""

    def test_a_missing_workspace_raises_instead_of_being_exec_d(self, tmp_path: Path):
        # Arrange: a project root with no Writer workspace at all.
        bare = tmp_path / "never-initialised"
        bare.mkdir()
        refusal = pytest.raises(CompileScriptMissing)
        # Act / Assert
        with refusal:
            build_inner_cmd(bare, "manuscript", {})

    def test_the_error_names_the_expected_workspace(self, tmp_path: Path):
        # Arrange
        bare = tmp_path / "never-initialised"
        bare.mkdir()
        expected = str(workspace_dir(bare))
        message = ""
        # Act
        try:
            resolve_compile_script(bare, "manuscript")
        except CompileScriptMissing as exc:
            message = str(exc)
        # Assert
        assert expected in message

    def test_the_error_names_the_project_root_it_came_from(self, tmp_path: Path):
        # Arrange
        bare = tmp_path / "never-initialised"
        bare.mkdir()
        message = ""
        # Act
        try:
            resolve_compile_script(bare, "manuscript")
        except CompileScriptMissing as exc:
            message = str(exc)
        # Assert
        assert f"project root={bare}" in message

    def test_an_unknown_doc_type_is_refused_by_the_leaf(self, project_root: Path):
        # Arrange
        refusal = pytest.raises(ValueError)
        # Act / Assert
        with refusal:
            build_inner_cmd(project_root, "not-a-real-doc-type", {})
class TestAFailureStatesItsReason:
    """The dict the poller returns, which is what the panel renders."""

    def test_a_failed_full_compile_carries_an_error_key(self):
        # Arrange
        runner_result = dict(PROD_RC127)
        # Act
        final = build_final_result(runner_result, pdf_url=None)
        # Assert
        assert final.get("error"), (
            "handleFailed reads result.error and falls back to the generic "
            "'Compilation failed'; without this key the user is never told "
            "why."
        )

    def test_the_error_names_the_exit_code(self):
        # Arrange
        runner_result = dict(PROD_RC127)
        # Act
        final = build_final_result(runner_result, pdf_url=None)
        # Assert
        assert "127" in final["error"]

    def test_the_transcript_still_reaches_the_log_pane(self):
        # Arrange
        runner_result = dict(PROD_RC127)
        # Act
        final = build_final_result(runner_result, pdf_url=None)
        # Assert
        assert "No such file or directory" in final["log"]

    def test_a_tex_failure_headlines_the_engine_error(self):
        # Arrange: same precedence the preview path uses — the engine's
        # own "! ..." line beats the generic exit-code message.
        runner_result = dict(PROD_TEX_FAILURE)
        # Act
        final = build_final_result(runner_result, pdf_url=None)
        # Assert
        assert "Unicode character" in final["error"]

    def test_a_tex_failure_prefers_the_cause_over_the_epilogue(self):
        # Arrange
        runner_result = dict(PROD_TEX_FAILURE)
        # Act
        final = build_final_result(runner_result, pdf_url=None)
        # Assert
        assert "==> Fatal error" not in final["error"]

    def test_a_successful_compile_acquires_no_error(self):
        # Arrange
        runner_result = {
            "success": True,
            "returncode": 0,
            "stdout": "compiled",
            "stderr": "",
        }
        # Act
        final = build_final_result(runner_result, pdf_url="/pdf/manuscript.pdf")
        # Assert
        assert final.get("error") is None

    def test_a_successful_compile_keeps_its_pdf_url(self):
        # Arrange
        runner_result = {
            "success": True,
            "returncode": 0,
            "stdout": "compiled",
            "stderr": "",
        }
        # Act
        final = build_final_result(runner_result, pdf_url="/pdf/manuscript.pdf")
        # Assert
        assert final["output_pdf"] == "/pdf/manuscript.pdf"


class TestThePdfIsLookedForWhereItIsWritten:
    """The compiled PDF lands inside the workspace, not at the project root.

    The compile script resolves its own PROJECT_ROOT from
    ``$(dirname $0)/../..`` — the WORKSPACE — then writes
    ``./01_manuscript/manuscript.pdf`` relative to that
    (``config_manuscript.yaml``, ``paths.compiled_pdf``). So fixing only
    the script path would have produced a green compile with no PDF found.
    """

    def test_a_pdf_written_inside_the_workspace_is_found(
        self, project_root: Path
    ):
        # Arrange: where the script really writes it.
        pdf = workspace_dir(project_root) / "01_manuscript" / "manuscript.pdf"
        pdf.parent.mkdir(parents=True, exist_ok=True)
        pdf.write_bytes(b"%PDF-1.4\n")
        # Act
        found = locate_compiled_pdf(project_root)
        # Assert
        assert found == pdf, (
            "the workspace copy is what the compile script produces; not "
            "finding it turns a successful compile into 'no PDF'."
        )

    def test_nothing_is_found_when_no_pdf_was_written(
        self, project_root: Path
    ):
        # Arrange: control — the lookup must not report a phantom PDF, or
        # the assertion above would pass on an empty tree too.
        expected = None
        # Act
        found = locate_compiled_pdf(project_root)
        # Assert
        assert found is expected

    def test_a_project_root_pdf_is_still_found_for_legacy_projects(
        self, project_root: Path
    ):
        # Arrange: pre-workspace projects kept the PDF at the project root.
        pdf = project_root / "manuscript.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        # Act
        found = locate_compiled_pdf(project_root)
        # Assert
        assert found == pdf


if __name__ == "__main__":
    import os

    pytest.main([os.path.abspath(__file__)])

# EOF
