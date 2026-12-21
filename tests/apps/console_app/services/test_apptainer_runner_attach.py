"""Which container ``run_in_user_allocation`` runs a command in.

WHY THIS TEST EXISTS. Operator ruling 2026-12-22 (uid 3403): no fallbacks.
The runner no longer looks a job up and falls back to a local ``apptainer
exec`` when it finds none: the caller states the SciTeX Workspace's job
(``user_workspace.ensure_workspace``), or ``job_id=None`` for a project that
has no Workspace yet, which runs on the Hub server and binds the project at
``/workspace``.

No mocks: the command builder is a pure function of the job list.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from apps.workspace.console_app.services.apptainer_runner import (
    allocation_cmd,
    container_project_root,
    run_in_user_allocation,
)

pytestmark = pytest.mark.django_db

_INNER = ["python", "-c", "print(1)"]
_PROJECT = Path("/srv/data/users/owner/proj/lab")


def _at_root(root: str) -> list[str]:
    """A command naming a path in the project: its root in the container."""
    return ["ls", root]


def test_the_job_has_no_default_so_every_caller_states_where_it_runs():
    # Arrange
    parameters = inspect.signature(run_in_user_allocation).parameters
    # Act
    default = parameters["job_id"].default
    # Assert
    assert default is inspect.Parameter.empty


def test_the_job_is_keyword_only_so_positional_calls_keep_their_meaning():
    # Arrange
    parameters = inspect.signature(run_in_user_allocation).parameters
    # Act
    kind = parameters["job_id"].kind
    # Assert
    assert kind is inspect.Parameter.KEYWORD_ONLY


def test_the_runner_no_longer_takes_attach():
    # Arrange
    parameters = inspect.signature(run_in_user_allocation).parameters
    # Act
    names = set(parameters)
    # Assert
    assert "attach" not in names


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


def test_with_a_job_the_project_root_is_in_the_user_s_home():
    # Arrange
    jobs = ["4242"]
    # Act
    root = container_project_root("alice", _PROJECT, jobs)
    # Assert
    assert root == "/home/alice/proj/lab"


def test_without_a_job_the_project_root_is_workspace():
    # Arrange
    jobs: list[str] = []
    # Act
    root = container_project_root("alice", _PROJECT, jobs)
    # Assert
    assert root == "/workspace"


def test_with_a_job_a_callable_command_gets_the_home_root():
    # Arrange
    jobs = ["4242"]
    # Act
    cmd = allocation_cmd("alice", _at_root, _PROJECT, jobs)
    # Assert
    assert cmd[-2:] == ["ls", "/home/alice/proj/lab"]


def test_without_a_job_a_callable_command_gets_workspace():
    # Arrange
    jobs: list[str] = []
    # Act
    cmd = allocation_cmd("alice", _at_root, _PROJECT, jobs)
    # Assert
    assert cmd[-2:] == ["ls", "/workspace"]
