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
    as_job_owner,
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
        "apptainer", "exec", "instance://scitex-alice", *_INNER,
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


# --- a root Hub steps into the user's job as the job's owner --------------
# SLURM refuses a step root creates in another user's job ("Unable to create
# step ... Access/permission denied", dev 2026-12-22), so the pane's tool runs
# and the catalogue listing failed. The terminal broker drops to the owner.

_SRUN = ["srun", "--overlap", "--jobid=4242", "apptainer", "exec", "instance://i"]


def _owner_cmd(django_user_model):
    django_user_model.objects.create_user(username="stepowner", password="x")
    return as_job_owner("stepowner", _SRUN, as_root=True)


def test_a_root_hub_drops_to_the_owner_before_srun(django_user_model):
    assert _owner_cmd(django_user_model)[0] == "setpriv"


def test_the_drop_names_the_owners_compute_uid(django_user_model):
    from apps.workspace.console_app.services.compute_identity import (
        compute_identity_for_username,
    )

    cmd = _owner_cmd(django_user_model)
    uid = compute_identity_for_username("stepowner").uid
    assert f"--reuid={uid}" in cmd


def test_the_step_starts_in_the_owners_compute_home(django_user_model):
    from apps.workspace.console_app.services.compute_identity import (
        compute_identity_for_username,
    )
    from apps.workspace.console_app.services.compute_user import compute_home

    cmd = _owner_cmd(django_user_model)
    home = compute_home(compute_identity_for_username("stepowner").uid)
    assert f"--chdir={home}" in cmd


def test_a_non_root_hub_runs_srun_as_itself():
    assert as_job_owner("anyone", _SRUN, as_root=False) == _SRUN


# --- the step uses `apptainer exec instance://NAME` ------------------------
# Apptainer has no `instance exec` (its instance commands are list, run,
# start, stats, stop): dev 2026-12-22, every Workspace tool and the catalogue
# listing exited 1 with apptainer's usage text.


def test_the_step_execs_into_the_instance_by_uri():
    cmd = allocation_cmd("alice", _INNER, _PROJECT, ["4242"])
    at = cmd.index("apptainer")
    assert cmd[at : at + 3] == ["apptainer", "exec", "instance://scitex-alice"]


def test_no_step_uses_instance_exec():
    cmd = allocation_cmd("alice", _INNER, _PROJECT, ["4242"])
    pairs = list(zip(cmd, cmd[1:]))
    assert ("instance", "exec") not in pairs
