"""The fixed job script: identity check first, Apptainer isolation flags, no network."""

from __future__ import annotations

from pathlib import Path

import pytest
from scitex_jupyter_helper.template import IDENTITY_MISMATCH_EXIT, JobSpec, render

TOKEN = "B" * 43


def _spec(**overrides) -> JobSpec:
    values = dict(
        uid=20001,
        gid=1_000_007,
        project_dir=Path("/opt/scitex/data/users/alice/proj/eeg"),
        project_folder="64512:77",
        dataset_root=Path("/opt/scitex/datasets"),
        session_dir=Path(
            "/opt/scitex/jupyter-sessions/0b3f6f7e-1a2b-4c3d-8e9f-0123456789ab"
        ),
        sif_path=Path("/opt/scitex/jupyter/sif/jupyter-1.sif"),
        apptainer=Path("/usr/bin/apptainer"),
        token=TOKEN,
        max_pids=256,
        mode="rw",
    )
    values.update(overrides)
    return JobSpec(**values)


def _exec_line(script: str) -> str:
    return next(
        ln for ln in script.splitlines() if ln.startswith("exec /usr/bin/apptainer")
    )


def test_the_identity_check_runs_before_apptainer():
    # Arrange
    script = render(_spec())
    # Act
    check = script.index('!= "20001 1000007 " ]')
    start = script.index("exec /usr/bin/apptainer")
    # Assert
    assert check < start and f"exit {IDENTITY_MISMATCH_EXIT}" in script


@pytest.mark.parametrize(
    "flag", ["--containall", "--no-home", "--cleanenv", "--net --network none"]
)
def test_apptainer_runs_with_every_isolation_flag(flag):
    # Arrange
    # Act
    line = _exec_line(render(_spec()))
    # Assert
    assert flag in line


def test_only_the_project_datasets_and_session_dirs_are_bound():
    # Arrange
    line = _exec_line(render(_spec()))
    # Act
    binds = [tok for tok in line.split() if ":" in tok and tok.startswith("/")]
    # Assert
    assert binds == [
        "/opt/scitex/data/users/alice/proj/eeg:/project:rw",
        "/opt/scitex/datasets:/datasets:ro",
        "/opt/scitex/jupyter-sessions/0b3f6f7e-1a2b-4c3d-8e9f-0123456789ab/home:/home/jovyan",
        "/opt/scitex/jupyter-sessions/0b3f6f7e-1a2b-4c3d-8e9f-0123456789ab/run:/run/jupyter",
    ]


def test_read_only_mode_binds_the_project_read_only():
    # Arrange
    # Act
    line = _exec_line(render(_spec(mode="ro")))
    # Assert
    assert "/opt/scitex/data/users/alice/proj/eeg:/project:ro" in line


def test_jupyter_listens_on_a_unix_socket_not_tcp():
    # Arrange
    # Act
    line = _exec_line(render(_spec()))
    # Assert
    assert "--ServerApp.sock=/run/jupyter/jupyter.sock" in line and "--ip" not in line


def test_the_token_is_exported_not_passed_in_argv():
    # Arrange
    script = render(_spec())
    # Act
    line = _exec_line(script)
    # Assert
    assert TOKEN not in line and f"export APPTAINERENV_JUPYTER_TOKEN={TOKEN}" in script


def test_a_bind_path_with_a_comma_is_refused():
    # Arrange
    spec = _spec(project_dir=Path("/opt/a,b"))
    # Act
    # Assert
    with pytest.raises(ValueError):
        render(spec)


@pytest.mark.parametrize(
    "name", ["JUPYTER_RUNTIME_DIR", "JUPYTER_DATA_DIR", "IPYTHONDIR", "MPLCONFIGDIR"]
)
def test_per_user_state_goes_to_the_session_home_not_the_host_home(name):
    # Arrange: apptainer ignores --env HOME, so each tool is pointed explicitly.
    # Act
    line = _exec_line(render(_spec()))
    # Assert
    assert f"--env {name}=/home/jovyan/" in line and "--env HOME=" not in line


def _identity_block(script: str) -> str:
    lines = script.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith('if [ "$(id -u)"'))
    end = next(i for i in range(start, len(lines)) if lines[i] == "fi")
    return "\n".join(lines[start : end + 1])


@pytest.mark.parametrize(
    "uid, gid, groups, expected_exit",
    [
        ("20001", "1000007", "1000007 20001", 0),  # what SLURM gives: P + private group
        ("20001", "1000007", "20001 1000007", 0),  # order does not matter
        ("20001", "1000007", "1000007", 90),  # private group missing: mismatch too
        ("20001", "1000007", "1000007 20001 998", 90),  # an extra group (e.g. docker)
        ("20001", "1000007", "1000007 20001 1000008", 90),  # a second project group
        ("1000", "1000007", "1000007 20001", 90),  # the hub uid
        ("20001", "20001", "20001", 90),  # no project gid
    ],
)
def test_the_rendered_identity_check_admits_exactly_p_and_the_private_group(
    tmp_path, uid, gid, groups, expected_exit
):
    # Arrange: run the script's real identity block with an emulated `id`.
    import subprocess

    fake = tmp_path / "id"
    fake.write_text(
        '#!/bin/bash\ncase "$1" in -u) echo %s;; -g) echo %s;; -G) echo %s;; esac\n'
        % (uid, gid, groups)
    )
    fake.chmod(0o755)
    block = _identity_block(render(_spec()))
    # Act
    proc = subprocess.run(
        ["bash", "-c", block + "\nexit 0"],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    # Assert
    assert proc.returncode == expected_exit



def test_the_pids_cap_is_set_after_the_identity_check_and_before_apptainer():
    # Arrange
    script = render(_spec())
    # Act
    check = script.index("IDENTITY MISMATCH")
    cap = script.index("ulimit -u 256")
    start = script.index("exec /usr/bin/apptainer")
    # Assert
    assert check < cap < start and "ulimit -Hc 0" in script


def test_the_rendered_pids_cap_really_limits_the_shell(tmp_path):
    # Arrange: run the script's ulimit line in bash and read the limit back.
    import subprocess

    line = next(ln for ln in render(_spec()).splitlines() if ln.startswith("ulimit -u "))
    # Act
    proc = subprocess.run(
        ["bash", "-c", line + " && ulimit -Hu && ulimit -Su"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    # Assert
    assert proc.stdout.split() == ["256", "256"]


@pytest.mark.parametrize("pids", [0, 63, 65537])
def test_a_pids_cap_out_of_range_is_refused(pids):
    # Arrange
    spec = _spec(max_pids=pids)
    # Act
    # Assert
    with pytest.raises(ValueError, match="max_pids"):
        render(spec)
