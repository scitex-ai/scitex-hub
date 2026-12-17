"""submit / cancel: sbatch --uid=U --gid=P with the fixed template, caps, no foreign jobs."""

from __future__ import annotations

import pytest
from scitex_jupyter_helper import jobs
from scitex_jupyter_helper.errors import HelperError

from .conftest import FAKE_HUB_UID, ME, MY_GID

SID = "0b3f6f7e-1a2b-4c3d-8e9f-0123456789ab"
SID2 = "1c4a7a8f-2b3c-4d4e-9f00-123456789abc"
GID = 1_000_007
PID = 7


@pytest.fixture
def ready(host, uid_is_a_group):
    """A host where uid ME is a compliant compute account and project 7 is recorded."""
    host.add_passwd(f"scitex-u{ME}:x:{ME}:{ME}::/nonexistent:/usr/sbin/nologin")
    (host.etc / "locked").write_text(f"scitex-u{ME}\n")
    host.make_project("alice", "eeg")
    host.seed_state("identities", {str(ME): "alice"})
    host.seed_state(
        "projects", {str(PID): {"gid": GID, "path": str(host.data / "alice/proj/eeg")}}
    )
    # The job uid is the test's own uid so the session dir can be chowned to it.
    host.cfg = host.config(uid_min=ME, uid_max=ME, hub_uid=FAKE_HUB_UID, hub_gid=MY_GID)
    return host


def _req(**overrides) -> dict:
    req = dict(service_id=SID, project_id=PID, uid=ME, token="C" * 43, mode="rw",
               cpus=2, mem_gb=4, time_min=59)  # fmt: skip
    req.update(overrides)
    return req


def _code(fn, *args) -> str:
    with pytest.raises(HelperError) as info:
        fn(*args)
    return info.value.code


def test_submit_runs_sbatch_as_the_users_uid_and_the_project_gid(ready):
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _req())
    # Assert
    argv, _ = ready.sbatch()
    assert f"--uid={ME}" in argv and f"--gid={GID}" in argv


def test_submit_pins_node_partition_and_resources(ready):
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _req())
    # Assert
    argv, _ = ready.sbatch()
    assert {"--nodelist=node01", "--partition=express", "--cpus-per-task=2",
            "--mem=4G", "--time=59"} <= set(argv)  # fmt: skip


def test_submit_sends_the_fixed_template_on_stdin_with_the_recorded_project(ready):
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _req())
    # Assert
    _, script = ready.sbatch()
    assert (
        f"{ready.data}/alice/proj/eeg:/project:rw" in script
        and "--containall" in script
    )


def test_the_token_never_reaches_sbatch_argv(ready):
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _req())
    # Assert
    argv, _ = ready.sbatch()
    assert not any("C" * 43 in a for a in argv)


def test_submit_returns_the_socket_and_log_in_the_session_dir(ready):
    # Arrange
    # Act
    out = jobs.submit(ready.cfg, ready.state(), _req())
    # Assert
    assert out == {
        "job_id": "4242",
        "socket_path": f"{ready.sessions}/{SID}/run/jupyter.sock",
        "log_path": f"{ready.sessions}/{SID}/log",
    }


def test_an_unknown_project_is_refused_and_nothing_submitted(ready):
    # Arrange
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req(project_id=8))
    # Assert
    assert code == "unknown_project" and ready.sbatch_count() == 0


def test_a_uid_outside_the_range_is_refused(ready):
    # Arrange
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req(uid=FAKE_HUB_UID))
    # Assert
    assert code == "uid_out_of_range" and ready.sbatch_count() == 0


@pytest.mark.parametrize(
    "overrides, expected",
    [({"cpus": 5}, "resources_over_cap"), ({"mem_gb": 9}, "resources_over_cap"),
     ({"time_min": 121}, "time_over_cap"), ({"cpus": 0}, "resources_over_cap")],
)  # fmt: skip
def test_resources_over_the_configured_caps_are_refused(ready, overrides, expected):
    # Arrange
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req(**overrides))
    # Assert
    assert code == expected


def test_a_tampered_image_is_refused(ready):
    # Arrange
    ready.sif.write_bytes(b"EVIL")
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req())
    # Assert
    assert code == "sif_checksum_mismatch" and ready.sbatch_count() == 0


def test_a_second_live_session_of_the_same_uid_is_refused(ready):
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _req())
    ready.set_squeue([("4242", ME, jobs.job_name(SID))])
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req(service_id=SID2))
    # Assert
    assert code == "per_uid_limit"


def test_a_reused_service_id_is_refused(ready):
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _req())
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req())
    # Assert
    assert code == "session_exists"


def test_a_non_numeric_sbatch_reply_is_refused(ready):
    # Arrange
    (ready.log / "sbatch-reply").write_text("Submitted; rm -rf /\n")
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _req())
    # Assert
    assert code == "sbatch_bad_reply"


def test_cancel_scancels_only_the_recorded_job(ready):
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _req())
    ready.set_squeue([("4242", ME, jobs.job_name(SID))])
    # Act
    jobs.cancel(ready.cfg, ready.state(), SID)
    # Assert
    assert "scancel 4242" in ready.calls()


def test_cancel_of_an_unknown_session_is_refused(ready):
    # Arrange
    # Act
    code = _code(jobs.cancel, ready.cfg, ready.state(), SID2)
    # Assert
    assert code == "unknown_session"


def test_cancel_refuses_when_the_live_job_has_another_owner(ready):
    # Arrange: the recorded job id now belongs to someone else's job.
    jobs.submit(ready.cfg, ready.state(), _req())
    ready.set_squeue([("4242", 20555, "someone-elses-job")])
    # Act
    code = _code(jobs.cancel, ready.cfg, ready.state(), SID)
    # Assert
    assert code == "job_identity_mismatch" and not any(
        c.startswith("scancel") for c in ready.calls()
    )



def test_submit_caps_processes_from_the_config(ready):
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _req())
    # Assert
    _, script = ready.sbatch()
    assert "ulimit -u 256" in script


def test_kill_all_cancels_every_live_recorded_job(ready):
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _req())
    ready.set_squeue([("4242", ME, jobs.job_name(SID))])
    # Act
    out = jobs.kill_all(ready.cfg, ready.state())
    # Assert
    assert out == {"cancelled": ["4242"], "mismatched": []} and "scancel 4242" in ready.calls()


def test_kill_all_never_cancels_a_job_that_changed_owner(ready):
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _req())
    ready.set_squeue([("4242", 20555, "someone-elses-job")])
    # Act
    out = jobs.kill_all(ready.cfg, ready.state())
    # Assert
    assert out["mismatched"] == ["4242"] and not any(c.startswith("scancel") for c in ready.calls())


def test_kill_all_with_nothing_live_cancels_nothing(ready):
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _req())
    # Act
    out = jobs.kill_all(ready.cfg, ready.state())
    # Assert
    assert out == {"cancelled": [], "mismatched": []}
