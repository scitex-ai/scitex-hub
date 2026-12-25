#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A full compile is completed by a new PDF, by nothing else.

The compile script once got an option it did not know. It printed its help,
ended with exit code 0, and the job was "completed" without a PDF. Real users,
projects and folders; the runner is a plain function that does what a script
would leave behind.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
import scitex_writer
from django.contrib.auth import get_user_model
from django.test import override_settings
from scitex_writer.workspace_layout import compile_script_relpath, workspace_dir

from apps.infra.project_app.models import Project
from apps.workspace.writer_app.assistant_actions import outcome
from apps.workspace.writer_app.views.editor.api.compilation_full_job import (
    COMPILATION_JOBS,
    SCRIPT_FLAGS,
    run_compilation_async,
    script_flags,
)
from tests.apps.console_app.services.recording_workspace import RUNNING, Workspace

PDFS = {
    "manuscript": "01_manuscript/manuscript.pdf",
    "supplementary": "02_supplementary/supplementary.pdf",
    "revision": "03_revision/revision.pdf",
}


@pytest.fixture
def project(tmp_path):
    with override_settings(BASE_DIR=tmp_path, MEDIA_ROOT=str(tmp_path / "media")):
        user = get_user_model().objects.create_user(f"pdf-{uuid.uuid4().hex[:10]}")
        made = Project.objects.create(name="paper", slug="paper", owner=user)
        root = tmp_path / "data" / "users" / user.username / "proj" / "paper"
        workspace_dir(root).mkdir(parents=True)
        yield made, root


def _pdf(root: Path, doc_type: str) -> Path:
    return workspace_dir(root) / PDFS[doc_type]


def _write(pdf: Path, text: str) -> None:
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_text(text)


def _job(project, doc_type="manuscript", writes=None) -> dict:
    """The finished job of a run that ends well and writes *writes*, or nothing."""
    from apps.infra.project_app.services.agent_environment import (
        configured_image_path,
    )

    made, root = project

    def runner(username, inner_cmd, project_dir, **options):
        if writes is not None:
            _write(_pdf(root, doc_type), writes)
        return {"success": True, "returncode": 0, "stdout": "Usage: ...", "stderr": ""}

    job_id = f"job-{uuid.uuid4().hex}"
    COMPILATION_JOBS[job_id] = {"status": "pending", "log": [], "result": None}
    run_compilation_async(
        job_id,
        made.id,
        doc_type,
        60,
        made.owner_id,
        runner=runner,
        workspace=Workspace([RUNNING], recorded=str(configured_image_path())).ensure,
    )
    return COMPILATION_JOBS.pop(job_id)


@pytest.mark.django_db
def test_a_run_without_a_pdf_is_failed(project):
    # Arrange
    # Act
    job = _job(project)
    # Assert
    assert (job["status"], job["result"]["success"]) == ("failed", False)


@pytest.mark.django_db
def test_a_run_without_a_pdf_says_so(project):
    # Arrange
    # Act
    job = _job(project)
    # Assert
    assert "made no PDF" in job["result"]["error"]


@pytest.mark.django_db
def test_the_pdf_of_an_earlier_compile_does_not_count(project):
    # Arrange
    _write(_pdf(project[1], "manuscript"), "earlier")
    # Act
    job = _job(project)
    # Assert
    assert (job["status"], job["result"]["output_pdf"]) == ("failed", None)


@pytest.mark.django_db
@pytest.mark.parametrize("doc_type", sorted(PDFS))
def test_a_new_pdf_completes_the_job(project, doc_type):
    # Arrange
    _write(_pdf(project[1], doc_type), "earlier")
    # Act
    job = _job(project, doc_type, writes="new one")
    # Assert
    assert (job["status"], Path(job["result"]["output_pdf"]).name) == (
        "completed",
        f"{doc_type}.pdf",
    )


# --- what the assistant tells the user ------------------------------------------


def test_the_assistant_does_not_report_a_pdf_that_is_not_there():
    # Arrange
    job = {"status": "completed", "result": {"success": True, "output_pdf": None}}
    # Act
    said = outcome(job, "manuscript", "alice/paper")
    # Assert
    assert (said.ok, said.data["error"]) == (False, "The compile made no PDF.")


def test_the_assistant_gives_the_reason_of_a_failure():
    # Arrange
    job = {"status": "failed", "result": {"error": "It made no PDF."}}
    # Act
    said = outcome(job, "manuscript", "alice/paper")
    # Assert
    assert (said.ok, said.data["error"]) == (False, "It made no PDF.")


def test_the_assistant_gives_the_address_of_the_pdf():
    # Arrange
    job = {"status": "completed", "result": {"output_pdf": "/pdf/manuscript.pdf"}}
    # Act
    said = outcome(job, "manuscript", "alice/paper")
    # Assert
    assert (said.ok, said.data["pdf"]) == (True, "/pdf/manuscript.pdf")


# --- the options ------------------------------------------------------------------


def _options_of(doc_type: str) -> set:
    """The long options the installed Writer's script for *doc_type* knows."""
    package = Path(scitex_writer.__file__).resolve().parent
    tail = compile_script_relpath(doc_type)
    script = next(
        folder / tail
        for folder in (package, package.parents[1])
        if (folder / tail).is_file()
    )
    parser = script.read_text(encoding="utf-8").split("parse_arguments()", 1)[1]
    parser = parser.split("esac", 1)[0]
    return set(re.findall(r"^\s*(?:-\w+ \| )?(--[a-z0-9-]+)\)", parser, re.M))


@pytest.mark.parametrize("doc_type", sorted(SCRIPT_FLAGS))
def test_every_option_given_is_one_the_script_knows(doc_type):
    # Arrange
    given = set(SCRIPT_FLAGS[doc_type].values())
    # Act
    unknown = given - _options_of(doc_type)
    # Assert
    assert unknown == set()


def test_light_needs_no_option():
    # Arrange
    options = {"color_mode": "light"}
    # Act
    flags = script_flags("manuscript", options)
    # Assert
    assert flags == ([], [])


def test_an_option_the_script_lacks_is_named_and_not_given():
    # Arrange
    options = {"track_changes": True, "color_mode": "dark"}
    # Act
    flags = script_flags("revision", options)
    # Assert
    assert flags == (["--dark-mode"], ["track_changes"])


# EOF
