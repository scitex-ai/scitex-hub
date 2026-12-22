"""Which container ``run_in_user_allocation`` runs a command in.

WHY THIS TEST EXISTS. Operator ruling 2026-12-22 (uid 3403): no fallbacks.
The runner runs only in the SciTeX Workspace of the project's owner: the
caller states its job (``user_workspace.ensure_workspace``); without one
nothing runs (there is no Hub-server ``apptainer exec`` for a project's
tools any more).

No mocks: the command builder is a pure function of the job.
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


def test_with_a_job_the_command_attaches_to_the_owner_s_instance():
    # Arrange
    job = "4242"
    # Act
    cmd = allocation_cmd("alice", _INNER, _PROJECT, job)
    # Assert
    assert cmd == [
        "srun", "--overlap", "--jobid=4242",
        "apptainer", "exec", "--env", "PYTHONPYCACHEPREFIX=/scratch/.pycache",
        "instance://scitex-alice", *_INNER,
    ]  # fmt: skip


def test_without_a_job_nothing_is_built_to_run():
    # Arrange
    job = ""
    # Act / Assert
    with pytest.raises(ValueError, match="only in its owner's Workspace"):
        allocation_cmd("alice", _INNER, _PROJECT, job)


def test_the_project_root_is_in_the_owner_s_home():
    # Arrange
    username = "alice"
    # Act
    root = container_project_root(username, _PROJECT)
    # Assert
    assert root == "/home/alice/proj/lab"


def test_an_organisation_s_project_root_is_in_its_home():
    # Arrange
    project = Path("/srv/data/organizations/lab-org/proj/lab")
    # Act
    root = container_project_root("lab-org", project)
    # Assert
    assert root == "/home/lab-org/proj/lab"


def test_a_callable_command_gets_the_home_root():
    # Arrange
    job = "4242"
    # Act
    cmd = allocation_cmd("alice", _at_root, _PROJECT, job)
    # Assert
    assert cmd[-2:] == ["ls", "/home/alice/proj/lab"]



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
    assert cmd[at : at + 5] == [
        "apptainer", "exec", "--env", "PYTHONPYCACHEPREFIX=/scratch/.pycache",
        "instance://scitex-alice",
    ]  # fmt: skip


def test_no_step_uses_instance_exec():
    cmd = allocation_cmd("alice", _INNER, _PROJECT, ["4242"])
    pairs = list(zip(cmd, cmd[1:]))
    assert ("instance", "exec") not in pairs
