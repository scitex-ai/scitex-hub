"""The terminal workload (operator 1A): same sandbox, no kernels, a terminal as landing page.

The request names a workload from a closed enum; everything it changes is
fixed text in the template. The sandbox flags are identical for both.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scitex_jupyter_helper import jobs
from scitex_jupyter_helper.protocol import ProtocolError, parse_request
from scitex_jupyter_helper.template import JobSpec, render

from .test_jobs import SID, _req, ready  # noqa: F401  (ready is a fixture)

SUBMIT = {"verb": "submit", "service_id": SID, "project_id": 7, "uid": 20001, "token": "C" * 43,
          "mode": "rw", "cpus": 1, "mem_gb": 1, "time_min": 30}  # fmt: skip


def _spec(workload: str) -> JobSpec:
    return JobSpec(uid=20001, gid=1_000_007, project_dir=Path("/data/u/alice/proj/p"), project_folder="64512:77",
                   dataset_root=Path("/datasets"), session_dir=Path("/var/lib/s/x"),
                   sif_path=Path("/var/lib/sif/j.sif"), apptainer=Path("/usr/bin/apptainer"),
                   token="T" * 43, max_pids=256, mode="rw", workload=workload)  # fmt: skip


def test_a_submit_without_workload_is_jupyter():
    # Arrange
    raw = json.dumps(SUBMIT).encode()
    # Act
    _, fields = parse_request(raw)
    # Assert
    assert fields["workload"] == "jupyter"


def test_a_submit_may_ask_for_the_terminal_workload():
    # Arrange
    raw = json.dumps({**SUBMIT, "workload": "terminal"}).encode()
    # Act
    _, fields = parse_request(raw)
    # Assert
    assert fields["workload"] == "terminal"


def test_an_unknown_workload_is_refused():
    # Arrange
    raw = json.dumps({**SUBMIT, "workload": "bash -c id"}).encode()
    # Act
    # Assert
    with pytest.raises(ProtocolError, match="bad_field"):
        parse_request(raw)


def test_the_terminal_workload_allows_no_kernel():
    # Arrange
    spec = _spec("terminal")
    # Act
    script = render(spec)
    # Assert
    assert "--KernelSpecManager.allowed_kernelspecs=scitex-no-kernels" in script


def test_the_terminal_workload_makes_every_kernel_unstartable():
    # Arrange: the allow-list alone did not stop POST /api/kernels {"name": "python3"}.
    spec = _spec("terminal")
    # Act
    script = render(spec)
    # Assert
    assert (
        "--KernelProvisionerFactory.default_provisioner_name=scitex-no-kernels"
        in script
    )


def test_the_jupyter_workload_keeps_the_default_provisioner():
    # Arrange
    spec = _spec("jupyter")
    # Act
    script = render(spec)
    # Assert
    assert "default_provisioner_name" not in script


def test_the_terminal_workload_lands_on_a_terminal():
    # Arrange
    spec = _spec("terminal")
    # Act
    script = render(spec)
    # Assert
    assert "--ServerApp.default_url=/lab/terminals/1" in script


def test_the_jupyter_workload_keeps_its_kernels():
    # Arrange
    spec = _spec("jupyter")
    # Act
    script = render(spec)
    # Assert
    assert "allowed_kernelspecs" not in script


@pytest.mark.parametrize(
    "flag", ["--containall", "--no-home", "--cleanenv", "--net --network none"]
)
def test_the_terminal_workload_keeps_every_sandbox_flag(flag):
    # Arrange
    spec = _spec("terminal")
    # Act
    script = render(spec)
    # Assert
    assert flag in script


def test_a_template_with_an_unknown_workload_is_refused():
    # Arrange
    spec = _spec("shell")
    # Act
    # Assert
    with pytest.raises(ValueError, match="workload"):
        render(spec)


def test_submit_sends_the_terminal_template_to_sbatch(ready):  # noqa: F811
    # Arrange
    req = _req(workload="terminal")
    # Act
    jobs.submit(ready.cfg, ready.state(), req)
    # Assert
    _, script = ready.sbatch()
    assert "--ServerApp.default_url=/lab/terminals/1" in script


def test_submit_records_the_workload(ready):  # noqa: F811
    # Arrange
    req = _req(workload="terminal")
    # Act
    jobs.submit(ready.cfg, ready.state(), req)
    # Assert
    with ready.state().locked() as data:
        assert data["jobs"][SID]["workload"] == "terminal"
