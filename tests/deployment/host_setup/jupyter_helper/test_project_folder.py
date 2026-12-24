"""A project folder that is exchanged after the helper checked it is never shown.

A member may write in the folder's parent, so the exchange can come at any
time: before the submit, while the job waits, or in the moment of the bind.
"""

# ruff: noqa: F811  (ready is a fixture)
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
from scitex_jupyter_helper import jobs
from scitex_jupyter_helper.bound_folder import first_command, identity
from scitex_jupyter_helper.template import render

from .test_jobs import PID, _code, _req, ready  # noqa: F401  (ready is a fixture)
from .test_template import _spec

#: Shows the command the folder that lies at the bind's source NOW, as the
#: mount does, and runs it: ``/project`` in the command becomes that folder.
APPTAINER = r"""
while [ $# -gt 0 ] && [ "$1" != "@SIF@" ]; do
  if [ "$1" = --bind ]; then case "$2" in *:/project:*) shown=$(readlink -f "${2%%:*}");; esac; fi
  shift
done
shift
args=(); for a in "$@"; do args+=("${a//\/project/$shown}"); done
exec "${args[@]}"
"""


@pytest.fixture
def secret(ready):
    folder = ready.root / "mnt-nas"
    folder.mkdir()
    (folder / "secret").write_text("not yours")
    return folder


def _exchange(host, target: Path, how: str) -> None:
    """Put something else in the place of alice's project."""
    path = host.data / "alice/proj/eeg"
    path.rename(host.data / "alice/proj/gone")
    if how == "link":
        path.symlink_to(target)
    elif how == "folder":
        path.mkdir()


@pytest.mark.parametrize("how", ["link", "folder", "nothing"])
def test_an_exchange_before_the_submit_is_refused(ready, secret, how):
    # Arrange
    _exchange(ready, secret, how)
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req())
    # Assert
    assert (code, ready.sbatch_count()) == ("project_folder_changed", 0)


@pytest.mark.parametrize("part", ["alice", "alice/proj"])
def test_a_link_further_up_in_the_path_is_refused(ready, part):
    # Arrange: the same folder at the end, but reached through a link.
    folder = ready.data / part
    folder.rename(ready.root / "moved")
    folder.symlink_to(ready.root / "moved")
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req())
    # Assert
    assert (code, ready.sbatch_count()) == ("project_folder_changed", 0)


def test_a_project_an_older_helper_recorded_must_be_checked_first(ready):
    # Arrange
    record = {"gid": 1_000_007, "path": str(ready.data / "alice/proj/eeg")}
    ready.seed_state("projects", {str(PID): record})
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req())
    # Assert
    assert (code, ready.sbatch_count()) == ("project_not_checked", 0)


def _exec_line(host, command: str) -> str:
    """The job's own Apptainer line, with *command* in the place of JupyterLab."""
    jobs.submit(host.cfg, host.state(), _req())
    line = host.sbatch()[1].splitlines()[-1]
    head, found, _ = line.partition(" jupyter lab ")
    assert found, "the job no longer starts JupyterLab last"
    return head + " " + command


def _start_with(host, line: str) -> subprocess.CompletedProcess:
    fake = host.bin / "apptainer"
    fake.write_text("#!/bin/bash\n" + APPTAINER.replace("@SIF@", str(host.sif)))
    fake.chmod(0o755)
    return subprocess.run(
        ["bash", "-c", line], capture_output=True, text=True, timeout=20
    )


@pytest.mark.parametrize("how", ["link", "folder"])
def test_an_exchange_while_the_job_waits_ends_it_before_anything_runs(
    ready, secret, how
):
    # Arrange: the submit was right; the exchange comes before the start.
    line = _exec_line(ready, "ls /project")
    _exchange(ready, secret, how)
    # Act
    result = _start_with(ready, line)
    # Assert
    assert (result.returncode, "secret" in result.stdout) == (90, False)


def test_the_checked_folder_is_shown(ready):
    # Arrange
    (ready.data / "alice/proj/eeg/data.csv").write_text("1\n")
    line = _exec_line(ready, "ls /project")
    # Act
    result = _start_with(ready, line)
    # Assert
    assert (result.returncode, result.stdout) == (0, "data.csv\n")


@pytest.mark.parametrize(
    "request_fields",
    [
        {"workload": "jupyter"},
        {"workload": "terminal"},
        {"workload": "batch", "token": None, "code": "print(1)", "time_min": 5},
    ],
    ids=lambda fields: fields["workload"],
)
def test_every_workload_checks_the_folder_as_its_first_command(ready, request_fields):
    # Arrange
    req = _req(**request_fields)
    # Act
    jobs.submit(ready.cfg, ready.state(), req)
    # Assert
    line = ready.sbatch()[1].splitlines()[-1]
    folder = identity(os.open(ready.data / "alice/proj/eeg", os.O_RDONLY))
    after_image = line.split(f" {ready.sif} ", 1)[1]
    assert (
        after_image.startswith("/bin/sh -c '[ ") and f" check /project {folder} " in after_image
    )


# --- the same with a real Apptainer, where there is one ---------------------


@pytest.fixture(scope="module")
def container():
    """``run(bind source, identity)`` in a real container."""
    apptainer = shutil.which("apptainer")
    image = os.environ.get("SCITEX_TEST_SIF", "")
    if not apptainer or not Path(image).is_file():
        pytest.skip("needs apptainer and an image: SCITEX_TEST_SIF=/path/to/image.sif")

    def run(source, folder):
        return subprocess.run(
            [apptainer, "exec", "--containall", "--no-home", "--cleanenv",
             "--bind", f"{source}:/project:rw", image,
             *shlex.split(first_command("/project", folder)), "ls", "/project"],
            capture_output=True, text=True, timeout=120,
        )  # fmt: skip

    return run


def test_a_real_container_sees_the_checked_folder(tmp_path, container):
    # Arrange
    (tmp_path / "eeg").mkdir()
    (tmp_path / "eeg/data.csv").write_text("1\n")
    folder = identity(os.open(tmp_path / "eeg", os.O_RDONLY))
    # Act
    result = container(tmp_path / "eeg", folder)
    # Assert
    assert (result.returncode, result.stdout) == (0, "data.csv\n")


def test_a_real_container_refuses_the_link_in_its_place(tmp_path, container):
    # Arrange
    (tmp_path / "eeg").mkdir()
    folder = identity(os.open(tmp_path / "eeg", os.O_RDONLY))
    (tmp_path / "nas").mkdir()
    (tmp_path / "nas/secret").write_text("not yours")
    (tmp_path / "eeg").rename(tmp_path / "gone")
    (tmp_path / "eeg").symlink_to(tmp_path / "nas")
    # Act
    result = container(tmp_path / "eeg", folder)
    # Assert
    assert (result.returncode, "secret" in result.stdout) == (90, False)


@pytest.mark.parametrize("folder", ["", "77", "1:2; id", "1:$(id)", "1:2\n", "-1:2"])
def test_a_job_script_takes_only_numbers_for_the_folder(folder):
    # Arrange
    spec = _spec(project_folder=folder)
    # Act
    # Assert
    with pytest.raises(ValueError, match="device:inode"):
        render(spec)
