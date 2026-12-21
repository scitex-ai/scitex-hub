"""Which container ``run_in_user_allocation`` runs a command in.

WHY THIS TEST EXISTS. The allocation's instance mounts only the user's home,
so a project the user can edit but does not own is not visible there. The
pane's container tools pass ``attach=False`` for such a project, which takes
the local ``apptainer exec`` that binds the project at ``/workspace``. Every
other caller keeps attaching by default.

No mocks: the command builder is a pure function of the job list.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from apps.workspace.console_app.services.apptainer_runner import (
    allocation_cmd,
    run_in_user_allocation,
)

pytestmark = pytest.mark.django_db

_INNER = ["python", "-c", "print(1)"]
_PROJECT = Path("/srv/data/users/owner/proj/lab")


def test_attaching_is_the_default_for_existing_callers():
    # Arrange
    parameters = inspect.signature(run_in_user_allocation).parameters
    # Act
    default = parameters["attach"].default
    # Assert
    assert default is True


def test_attach_is_keyword_only_so_positional_calls_keep_their_meaning():
    # Arrange
    parameters = inspect.signature(run_in_user_allocation).parameters
    # Act
    kind = parameters["attach"].kind
    # Assert
    assert kind is inspect.Parameter.KEYWORD_ONLY


def test_with_a_job_the_command_attaches_to_the_user_s_instance():
    # Arrange
    jobs = ["4242"]
    # Act
    cmd = allocation_cmd("alice", _INNER, _PROJECT, jobs)
    # Assert
    assert cmd == [
        "srun", "--overlap", "--jobid=4242",
        "apptainer", "instance", "exec", "scitex-alice", *_INNER,
    ]  # fmt: skip


def test_without_a_job_the_project_is_bound_at_workspace():
    # Arrange
    jobs: list[str] = []
    # Act
    cmd = allocation_cmd("alice", _INNER, _PROJECT, jobs)
    # Assert
    assert cmd[cmd.index("--bind") + 1] == f"{_PROJECT}:/workspace:rw"


def test_without_a_job_the_container_sees_no_home():
    # Arrange
    jobs: list[str] = []
    # Act
    cmd = allocation_cmd("alice", _INNER, _PROJECT, jobs)
    # Assert
    assert {"--contain", "--cleanenv", "--no-home"} <= set(cmd)


def test_without_a_job_only_the_project_is_bound():
    # Arrange
    jobs: list[str] = []
    # Act
    cmd = allocation_cmd("alice", _INNER, _PROJECT, jobs)
    # Assert
    assert cmd.count("--bind") == 1
