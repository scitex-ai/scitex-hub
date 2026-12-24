#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Where slots are named, a full compile goes through scitex-writer's own one.

Real users and projects; scitex-writer's compile functions are replaced by a
plain object with their signature that records the call and writes the PDF.
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from scitex_writer.workspace_layout import workspace_dir

from apps.infra.project_app.models import Project, ProjectMembership
from apps.workspace.console_app.services.user_workspace import WorkspaceUnavailable
from apps.workspace.writer_app.services.compiler import compile_port
from apps.workspace.writer_app.services.writer import slot_compile
from apps.workspace.writer_app.views.editor.api.compilation_full_job import (
    COMPILATION_JOBS,
    run_compilation_async,
)

pytestmark = pytest.mark.django_db


class Leaf:
    """``scitex_writer.compile``, as far as this path uses it."""

    class ClaimsStore:
        def __init__(self, dsn="", project_scope=""):
            self.dsn, self.project_scope = dsn, project_scope

        @classmethod
        def none(cls):
            return cls()

    def __init__(self, **answer):
        self.answer = {"success": True, "exit_code": 0, "stdout": "done", **answer}
        self.calls, self.person, self.people = [], None, []

    @contextmanager
    def compiling_for(self, person):
        self.person = person
        yield
        self.person = None

    def _compile(self, doc_type, folder, pdf, project_dir, **options):
        self.calls.append((doc_type, project_dir, options))
        self.people.append(self.person)
        if self.answer["success"]:
            made = workspace_dir(Path(project_dir)) / folder / pdf
            made.parent.mkdir(parents=True, exist_ok=True)
            made.write_text(uuid.uuid4().hex)
        return self.answer

    def manuscript(self, project_dir, **options):
        return self._compile(
            "manuscript", "01_manuscript", "manuscript.pdf", project_dir, **options
        )

    def revision(self, project_dir, **options):
        return self._compile(
            "revision", "03_revision", "revision.pdf", project_dir, **options
        )


@pytest.fixture
def slots():
    before = os.environ.get(slot_compile.SLOTS)
    os.environ[slot_compile.SLOTS] = "/slots/1:/slots/2"
    yield
    os.environ.pop(slot_compile.SLOTS)
    if before is not None:
        os.environ[slot_compile.SLOTS] = before


@pytest.fixture
def project(tmp_path):
    with override_settings(BASE_DIR=tmp_path, MEDIA_ROOT=str(tmp_path / "media")):
        user = get_user_model().objects.create_user(f"slot-{uuid.uuid4().hex[:10]}")
        made = Project.objects.create(name="paper", slug="paper", owner=user)
        root = tmp_path / "data" / "users" / user.username / "proj" / "paper"
        workspace_dir(root).mkdir(parents=True)
        yield made, root


def _never(*args, **kwargs):
    raise AssertionError("a compile started in the Workspace")


def _job(project, leaf, doc_type="manuscript", **options) -> dict:
    job_id = f"job-{uuid.uuid4().hex}"
    COMPILATION_JOBS[job_id] = {"status": "pending", "log": [], "result": None}
    run_compilation_async(
        job_id, project.id, doc_type, 60, project.owner_id, options,
        runner=_never, workspace=_never, leaf=leaf,
    )  # fmt: skip
    return COMPILATION_JOBS.pop(job_id)


@pytest.mark.parametrize("doc_type", ["manuscript", "revision"])
def test_the_paper_is_compiled_by_the_leaf_and_not_in_a_workspace(
    project, slots, doc_type
):
    # Arrange
    leaf = Leaf()
    # Act
    job = _job(project[0], leaf, doc_type)
    # Assert
    assert (job["status"], [call[0] for call in leaf.calls]) == ("completed", [doc_type])


def test_the_leaf_gets_the_projects_own_folder(project, slots):
    # Arrange
    leaf = Leaf()
    # Act
    _job(project[0], leaf)
    # Assert
    assert Path(leaf.calls[0][1]) == project[1]


def test_the_leaf_is_told_dark_and_no_figures(project, slots):
    # Arrange
    leaf = Leaf()
    # Act
    _job(project[0], leaf, color_mode="dark", no_figs=True)
    # Assert
    options = leaf.calls[0][2]
    assert (options["dark_mode"], options["no_figs"]) == (True, True)


def test_the_paper_waits_in_the_name_of_who_asked(project, slots):
    # Arrange
    leaf = Leaf()
    # Act
    _job(project[0], leaf)
    # Assert
    assert leaf.people == [project[0].owner]


def test_the_claims_never_come_from_the_servers_own_store(project, slots):
    # Arrange
    leaf = Leaf()
    # Act
    _job(project[0], leaf)
    # Assert
    assert isinstance(leaf.calls[0][2]["claims_store"], Leaf.ClaimsStore)


def test_a_failure_carries_the_leafs_reason(project, slots):
    # Arrange
    leaf = Leaf(success=False, exit_code=None, error="PDFs cannot be made right now")
    # Act
    job = _job(project[0], leaf)
    # Assert
    assert (job["status"], job["result"]["error"]) == (
        "failed",
        "PDFs cannot be made right now",
    )


def test_a_stranger_cannot_compile_the_project(project, slots):
    # Arrange
    stranger = get_user_model().objects.create_user(f"else-{uuid.uuid4().hex[:8]}")
    # Act
    # Assert
    with pytest.raises(WorkspaceUnavailable):
        slot_compile.compile_in_slot(
            stranger, project[0], project[1], "manuscript", {}, timeout=60, leaf=Leaf()
        )


def test_a_collaborator_can(project, slots):
    # Arrange
    member = get_user_model().objects.create_user(f"with-{uuid.uuid4().hex[:8]}")
    ProjectMembership.objects.create(
        project=project[0], user=member, permission_level="write"
    )
    # Act
    result = slot_compile.compile_in_slot(
        member, project[0], project[1], "manuscript", {}, timeout=60, leaf=Leaf()
    )
    # Assert
    assert result["success"]


def test_only_a_writer_that_knows_containers_is_used():
    # Arrange
    from scitex_writer import compile as port

    knows = hasattr(port, "compiling_for")
    # Act
    try:
        used = compile_port() is port
    except RuntimeError:
        used = False
    # Assert
    assert used == knows


@pytest.mark.parametrize("value, named", [("", False), (" : ", False), ("/a:/b", True)])
def test_an_empty_setting_names_no_container(slots, value, named):
    # Arrange
    os.environ[slot_compile.SLOTS] = value
    # Act
    answer = slot_compile.slots_are_named()
    # Assert
    assert answer is named


# EOF
