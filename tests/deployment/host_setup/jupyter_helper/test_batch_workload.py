"""The batch workload: a short Python program in the same per-user sandbox.

The program text travels in the request, but only as data: the helper writes
it to ``<session>/job/main.py`` (root:<uid group> 0640, O_EXCL, no symlink
follow) and the fixed template runs ``python3 -I /job/main.py`` with the job
dir bound read-only. The code never appears in the script or in sbatch argv.
Batch jobs have their own caps and their own concurrency pool.
"""

from __future__ import annotations

import json
import os
import socket
import stat
from pathlib import Path

import pytest
from scitex_jupyter_helper import config as config_mod
from scitex_jupyter_helper import jobs
from scitex_jupyter_helper.errors import HelperError
from scitex_jupyter_helper.protocol import (
    MAX_REQUEST_BYTES,
    ProtocolError,
    parse_request,
)
from scitex_jupyter_helper.sweep import LOG_TTL, SCRATCH_TTL, TRASH, collect, sweep
from scitex_jupyter_helper.template import JobSpec, render

from .conftest import ME
from .test_jobs import SID, SID2, _req, ready  # noqa: F401  (ready is a fixture)
from .test_review_fixes import _serve

SID3 = "2d5b8b90-3c4d-4e5f-8a01-23456789abcd"
CODE = 'print("MARKER-7f3a")\n'

SUBMIT = {"verb": "submit", "service_id": SID, "project_id": 7, "uid": 20001,
          "mode": "ro", "cpus": 1, "mem_gb": 1, "time_min": 10,
          "workload": "batch", "code": CODE}  # fmt: skip


def _batch(**overrides) -> dict:
    req = _req(workload="batch", code=CODE, cpus=1, mem_gb=1, time_min=10)
    del req["token"]
    req.update(overrides)
    return req


def _code(fn, *args) -> str:
    with pytest.raises(HelperError) as info:
        fn(*args)
    return info.value.code


def _ours(line: str) -> str:
    """Prefix a sacct status line with this session's job name and uid."""
    return f"{jobs.job_name(SID)}|{ME}|{line}" if line.strip() else line


def _raised(exc_type, fn, *args):
    with pytest.raises(exc_type) as info:
        fn(*args)
    return info.value


def _proto_code(obj) -> str:
    with pytest.raises(ProtocolError) as info:
        parse_request(json.dumps(obj).encode())
    return info.value.code


def _spec(**kw) -> JobSpec:
    values = {"uid": 20001, "gid": 1_000_007,
              "project_dir": Path("/data/u/alice/proj/p"),
              "project_folder": "64512:77",
              "dataset_root": Path("/datasets"), "session_dir": Path("/var/lib/s/x"),
              "sif_path": Path("/var/lib/sif/j.sif"),
              "apptainer": Path("/usr/bin/apptainer"), "token": None,
              "max_pids": 256, "mode": "ro", "workload": "batch"}  # fmt: skip
    values.update(kw)
    return JobSpec(**values)


# -- protocol ----------------------------------------------------------------------


def test_a_batch_submit_parses_without_a_token():
    # Arrange
    raw = json.dumps(SUBMIT).encode()
    # Act
    _, fields = parse_request(raw)
    # Assert
    assert (fields["workload"], fields["code"], fields["token"]) == (
        "batch",
        CODE,
        None,
    )


def test_a_batch_submit_without_code_is_refused():
    # Arrange
    req = {k: v for k, v in SUBMIT.items() if k != "code"}
    # Act
    code = _proto_code(req)
    # Assert
    assert code == "missing_field"


def test_a_batch_submit_with_a_token_is_refused():
    # Arrange
    req = {**SUBMIT, "token": "A" * 43}
    # Act
    code = _proto_code(req)
    # Assert
    assert code == "unknown_field"


@pytest.mark.parametrize("workload", ["jupyter", "terminal"])
def test_code_given_to_an_interactive_workload_is_refused(workload):
    # Arrange
    req = {**SUBMIT, "workload": workload, "token": "A" * 43}
    # Act
    code = _proto_code(req)
    # Assert
    assert code == "unknown_field"


def test_an_interactive_submit_still_needs_its_token():
    # Arrange
    req = {**SUBMIT, "workload": "jupyter"}
    del req["code"]
    # Act
    code = _proto_code(req)
    # Assert
    assert code == "missing_field"


@pytest.mark.parametrize(
    "value",
    ["", "x" * 65537, "é" * 32769, "a\0b", 5, None, ["print(1)"], {"a": 1}, True],
)
def test_bad_code_is_refused(value):
    # Arrange
    req = {**SUBMIT, "code": value}
    # Act
    code = _proto_code(req)
    # Assert
    assert code == "bad_field"


def test_code_that_is_not_valid_utf8_is_refused():
    # Arrange: a lone surrogate escape decodes to a str that has no UTF-8 form.
    raw = json.dumps(SUBMIT).replace("MARKER", "\\ud800").encode()
    # Act
    exc = _raised(ProtocolError, parse_request, raw)
    # Assert
    assert exc.code == "bad_field"


def test_the_largest_code_fits_even_when_every_byte_is_escaped():
    # Arrange: 64 KiB of control characters, each escaped as \u00XX (6 bytes).
    raw = json.dumps({**SUBMIT, "code": "\x01" * 65536}).encode()
    # Act
    _, fields = parse_request(raw)
    # Assert
    assert len(raw) <= MAX_REQUEST_BYTES and len(fields["code"]) == 65536


def test_code_of_exactly_64_kib_is_accepted():
    # Arrange
    raw = json.dumps({**SUBMIT, "code": "é" * 32768}).encode()
    # Act
    _, fields = parse_request(raw)
    # Assert
    assert len(fields["code"].encode()) == 65536


def test_job_status_takes_only_a_service_id():
    # Arrange
    raw = json.dumps({"verb": "job_status", "service_id": SID}).encode()
    # Act
    verb, fields = parse_request(raw)
    # Assert
    assert (verb, fields) == ("job_status", {"service_id": SID})


@pytest.mark.parametrize("extra", [{"job_id": "1"}, {"uid": 1}])
def test_job_status_refuses_extra_fields(extra):
    # Arrange
    req = {"verb": "job_status", "service_id": SID, **extra}
    # Act
    code = _proto_code(req)
    # Assert
    assert code == "unknown_field"


# -- template ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["--containall", "--no-home", "--cleanenv", "--net --network none",
     "--pwd /project", "/job:ro", "python3 -I /job/main.py",
     "/data/u/alice/proj/p:/project:ro", "/datasets:/datasets:ro",
     "ulimit -u 256", "exit 90", "--no-mount hostfs,bind-paths,cwd",
     "--env XDG_CACHE_HOME=/tmp/home/.cache", "--env PYTHONUSERBASE=/tmp/home/.local",
     "HOME=/tmp/home exec python3 -I /job/main.py"],
)  # fmt: skip
def test_the_batch_template_keeps_the_sandbox(text):
    # Arrange
    spec = _spec()
    # Act
    script = render(spec)
    # Assert
    assert text in script


@pytest.mark.parametrize(
    "text",
    ["TOKEN", "jupyter lab", "/run/jupyter", "/var/lib/s/x/run",
     "/var/lib/s/x/home", "/home/jovyan"],
)  # fmt: skip
def test_the_batch_template_has_no_token_server_or_socket(text):
    # Arrange
    spec = _spec()
    # Act
    script = render(spec)
    # Assert
    assert text not in script


@pytest.mark.parametrize(
    "text",
    ["/var/lib/s/x/home:/home/jovyan", "--env XDG_CACHE_HOME=/home/jovyan/.cache"],
)
def test_an_interactive_template_still_binds_the_session_home(text):
    # Arrange
    spec = _spec(workload="jupyter", token="T" * 43)
    # Act
    script = render(spec)
    # Assert
    assert text in script


def test_an_interactive_template_keeps_the_host_mounts():
    # Arrange
    spec = _spec(workload="jupyter", token="T" * 43)
    # Act
    script = render(spec)
    # Assert
    assert "--no-mount" not in script


def test_the_batch_home_is_made_by_a_fixed_line():
    # Arrange: no value of the request or the spec enters the home setup.
    spec = _spec()
    # Act
    script = render(spec)
    # Assert
    assert "/bin/sh -c 'mkdir -p -m 700 /tmp/home && HOME=/tmp/home exec" in script


def test_a_batch_template_with_a_token_is_refused():
    # Arrange
    spec = _spec(token="T" * 43)
    # Act
    # Assert
    with pytest.raises(ValueError, match="token"):
        render(spec)


def test_an_interactive_template_without_a_token_is_refused():
    # Arrange
    spec = _spec(workload="jupyter")
    # Act
    # Assert
    with pytest.raises(ValueError, match="token"):
        render(spec)


# -- submit ------------------------------------------------------------------------


def test_the_code_never_reaches_the_script_or_argv(ready):  # noqa: F811
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _batch())
    # Assert
    argv, script = ready.sbatch()
    assert "MARKER-7f3a" not in script and not any("MARKER" in a for a in argv)


def test_a_batch_submit_sends_the_batch_template(ready):  # noqa: F811
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _batch())
    # Assert
    _, script = ready.sbatch()
    assert "python3 -I /job/main.py" in script and "--network none" in script


def test_a_batch_submit_returns_the_job_and_its_log(ready):  # noqa: F811
    # Arrange
    # Act
    out = jobs.submit(ready.cfg, ready.state(), _batch())
    # Assert
    assert out == {"job_id": "4242", "log_path": f"{ready.sessions}/{SID}/log"}


def test_a_batch_submit_records_the_batch_workload(ready):  # noqa: F811
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _batch())
    # Assert
    with ready.state().locked() as data:
        assert data["jobs"][SID]["workload"] == "batch"


def test_the_job_dir_is_helper_owned_and_readable_by_the_uid_group(ready):  # noqa: F811
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _batch())
    # Act
    st = (ready.sessions / SID / "job").lstat()
    # Assert
    assert (
        stat.S_ISDIR(st.st_mode),
        stat.S_IMODE(st.st_mode),
        st.st_uid,
        st.st_gid,
    ) == (
        True,
        0o750,
        os.geteuid(),
        ME,
    )


def test_main_py_holds_the_code_helper_owned_0640(ready):  # noqa: F811
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _batch())
    path = ready.sessions / SID / "job" / "main.py"
    # Act
    st = path.lstat()
    # Assert
    assert (
        path.read_text(),
        stat.S_ISREG(st.st_mode),
        stat.S_IMODE(st.st_mode),
        st.st_uid,
        st.st_gid,
    ) == (CODE, True, 0o640, os.geteuid(), ME)


def test_a_batch_session_has_no_socket_dir(ready):  # noqa: F811
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _batch())
    # Assert
    assert not (ready.sessions / SID / "run").exists()


def test_a_batch_session_has_no_home_dir(ready):  # noqa: F811
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _batch())
    # Assert
    assert not (ready.sessions / SID / "home").exists()


def test_a_batch_job_is_never_requeued(ready):  # noqa: F811
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _batch())
    # Assert
    assert "--no-requeue" in ready.sbatch()[0]


def test_an_interactive_job_keeps_the_default_requeue(ready):  # noqa: F811
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _req())
    # Assert
    assert "--no-requeue" not in ready.sbatch()[0]


def test_a_batch_log_uses_the_batch_log_cap(ready):  # noqa: F811
    # Arrange: batch_max_log_mb defaults to 5 (max_log_mb to 50).
    # Act
    jobs.submit(ready.cfg, ready.state(), _batch())
    # Assert
    assert f"head -c {5 * 1024 * 1024} " in ready.sbatch()[1]


def test_an_interactive_log_keeps_the_session_log_cap(ready):  # noqa: F811
    # Arrange
    # Act
    jobs.submit(ready.cfg, ready.state(), _req())
    # Assert
    assert f"head -c {50 * 1024 * 1024} " in ready.sbatch()[1]


def test_an_existing_main_py_is_refused(tmp_path):
    # Arrange
    (tmp_path / "main.py").write_text("old")
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    # Act
    try:
        code = _code(jobs.write_job_file, fd, ME, CODE)
    finally:
        os.close(fd)
    # Assert
    assert code == "job_file_exists" and (tmp_path / "main.py").read_text() == "old"


def test_a_symlink_planted_as_main_py_is_never_followed(tmp_path):
    # Arrange
    target = tmp_path / "victim"
    target.write_text("precious")
    job = tmp_path / "job"
    job.mkdir()
    os.symlink(target, job / "main.py")
    fd = os.open(job, os.O_RDONLY | os.O_DIRECTORY)
    # Act
    try:
        code = _code(jobs.write_job_file, fd, ME, CODE)
    finally:
        os.close(fd)
    # Assert
    assert code == "job_file_exists" and target.read_text() == "precious"


def test_an_existing_job_dir_is_refused(tmp_path):
    # Arrange
    (tmp_path / "job").mkdir()
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    # Act
    try:
        code = _code(jobs.make_job_dir, fd, ME, CODE)
    finally:
        os.close(fd)
    # Assert
    assert code == "job_file_exists"


# -- caps --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides, expected",
    [({"cpus": 3}, "resources_over_cap"), ({"mem_gb": 5}, "resources_over_cap"),
     ({"time_min": 31}, "time_over_cap"), ({"cpus": 0}, "resources_over_cap")],
)  # fmt: skip
def test_batch_resources_use_the_batch_caps(ready, overrides, expected):  # noqa: F811
    # Arrange: the global caps (4 cpus, 8 GB, 120 min) would allow these.
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _batch(**overrides))
    # Assert
    assert code == expected and ready.sbatch_count() == 0


def test_batch_caps_never_exceed_the_global_caps(ready):  # noqa: F811
    # Arrange: batch allows 2 cpus by default, the global cap is 1.
    cfg = ready.config(uid_min=ME, uid_max=ME, hub_uid=999, caps={"max_cpus": 1})
    # Act
    code = _code(jobs.submit, cfg, ready.state(), _batch(cpus=2))
    # Assert
    assert code == "resources_over_cap"


def _live(host, *rows):
    host.set_squeue([(job_id, ME, jobs.job_name(sid)) for job_id, sid in rows])


def test_an_open_jupyter_session_does_not_block_a_batch_job(ready):  # noqa: F811
    # Arrange: max_per_uid is 1 for interactive sessions.
    jobs.submit(ready.cfg, ready.state(), _req())
    _live(ready, ("4242", SID))
    (ready.log / "sbatch-reply").write_text("4243\n")
    # Act
    out = jobs.submit(ready.cfg, ready.state(), _batch(service_id=SID2))
    # Assert
    assert out["job_id"] == "4243"


def test_a_running_batch_job_does_not_block_a_jupyter_session(ready):  # noqa: F811
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _batch())
    _live(ready, ("4242", SID))
    (ready.log / "sbatch-reply").write_text("4243\n")
    # Act
    out = jobs.submit(ready.cfg, ready.state(), _req(service_id=SID2))
    # Assert
    assert out["job_id"] == "4243"


def test_a_third_batch_job_of_one_uid_is_refused(ready):  # noqa: F811
    # Arrange: batch_max_per_uid defaults to 2.
    _live(ready, ("4242", SID), ("4243", SID2))  # both stay live in squeue
    jobs.submit(ready.cfg, ready.state(), _batch())
    (ready.log / "sbatch-reply").write_text("4243\n")
    jobs.submit(ready.cfg, ready.state(), _batch(service_id=SID2))
    # Act
    code = _code(jobs.submit, ready.cfg, ready.state(), _batch(service_id=SID3))
    # Assert
    assert code == "per_uid_limit"


def test_the_batch_pool_has_its_own_global_cap(ready):  # noqa: F811
    # Arrange
    cfg = ready.config(
        uid_min=ME, uid_max=ME, hub_uid=999,
        caps={"batch_max_active": 2, "batch_max_per_uid": 5},
    )  # fmt: skip
    _live(ready, ("4242", SID), ("4243", SID2))  # both stay live in squeue
    jobs.submit(cfg, ready.state(), _batch())
    (ready.log / "sbatch-reply").write_text("4243\n")
    jobs.submit(cfg, ready.state(), _batch(service_id=SID2))
    # Act
    code = _code(jobs.submit, cfg, ready.state(), _batch(service_id=SID3))
    # Assert
    assert code == "capacity_reached"


# -- cancel ------------------------------------------------------------------------


def test_cancel_scancels_a_batch_job(ready):  # noqa: F811
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _batch())
    _live(ready, ("4242", SID))
    # Act
    out = jobs.cancel(ready.cfg, ready.state(), SID)
    # Assert
    assert (
        out == {"job_id": "4242", "was_live": True} and "scancel 4242" in ready.calls()
    )


# -- job_status --------------------------------------------------------------------


def test_a_lost_node_is_told_from_a_failed_program():
    # Arrange
    line = "scitex-x|20001|{}|1:0|5|00:00.120\n"
    # Act
    told = [
        jobs.parse_sacct(line.format(state))[1]["scheduler_state"]
        for state in ("NODE_FAIL", "FAILED", "WEIRD")
    ]
    # Assert
    assert told == ["NODE_FAIL", "FAILED", ""]


@pytest.mark.parametrize(
    "sacct, expected",
    [
        ("COMPLETED|0:0|42|00:03.512\n", ("completed", 0, 42, 3.512)),
        ("FAILED|1:0|5|00:00.120\n", ("failed", 1, 5, 0.12)),
        ("FAILED|90:0|1|00:00.010\n", ("failed", 90, 1, 0.01)),
        ("CANCELLED by 20001|0:15|60|01:00:02\n", ("cancelled", 0, 60, 3602.0)),
        ("TIMEOUT|0:0|1800|1-02:03:04\n", ("timeout", 0, 1800, 93784.0)),
        ("OUT_OF_MEMORY|0:125|10|00:01.000\n", ("out_of_memory", 0, 10, 1.0)),
        ("NODE_FAIL|0:0|7|00:00:00\n", ("failed", 0, 7, 0.0)),
        ("RUNNING|0:0|12|00:00:00\n", ("running", None, 12, 0.0)),
        ("PENDING|0:0|0|00:00:00\n", ("pending", None, 0, 0.0)),
        ("", ("unknown", None, 0, 0.0)),
        ("WEIRD|x|y|z\n", ("unknown", None, 0, 0.0)),
        ("PENDING|0:0\n", ("unknown", None, 0, 0.0)),
        ("COMPLETED|0:0|abc|nonsense\n", ("completed", 0, 0, 0.0)),
    ],
)
def test_job_status_normalises_sacct(ready, sacct, expected):  # noqa: F811
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _batch())
    ready.set_sacct("4242", "".join(_ours(ln) for ln in sacct.splitlines(True)))
    # Act
    out = jobs.job_status(ready.cfg, ready.state(), SID)
    out.pop("scheduler_state")  # test_a_lost_node_is_told_from_a_failed_program
    # Assert
    assert out == dict(
        zip(
            ("job_id", "state", "exit_code", "elapsed_s", "cpu_s"),
            ("4242", *expected),
            strict=True,
        )
    )


def test_job_status_asks_sacct_for_only_the_recorded_job(ready):  # noqa: F811
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _batch())
    ready.set_sacct("4242", _ours("COMPLETED|0:0|1|00:00.100\n"))
    # Act
    jobs.job_status(ready.cfg, ready.state(), SID)
    # Assert
    assert ready.sacct_argv() == [
        "-n", "-X", "-P", "-j", "4242",
        "-o", "JobName,UID,State,ExitCode,ElapsedRaw,TotalCPU",
    ]  # fmt: skip


def test_job_status_answers_when_sacct_reports_the_recorded_owner_and_name(ready):  # noqa: F811
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _batch())
    ready.set_sacct("4242", f"{jobs.job_name(SID)}|{ME}|COMPLETED|0:0|3|00:01.000\n")
    # Act
    out = jobs.job_status(ready.cfg, ready.state(), SID)
    # Assert
    assert out["state"] == "completed"


@pytest.mark.parametrize(
    "line",
    [f"someone-elses-job|{ME}|COMPLETED|0:0|3|00:01.000\n",
     "scitex-jupyter-0b3f6f7e|20555|COMPLETED|0:0|3|00:01.000\n",
     "scitex-jupyter-0b3f6f7e|root|COMPLETED|0:0|3|00:01.000\n"],
)  # fmt: skip
def test_job_status_refuses_a_job_with_another_owner_or_name(ready, line):  # noqa: F811
    # Arrange: the recorded job id now belongs to someone else's job.
    jobs.submit(ready.cfg, ready.state(), _batch())
    ready.set_sacct("4242", line)
    # Act
    code = _code(jobs.job_status, ready.cfg, ready.state(), SID)
    # Assert
    assert code == "job_identity_mismatch"


def test_job_status_of_an_unknown_session_is_refused(ready):  # noqa: F811
    # Arrange
    # Act
    code = _code(jobs.job_status, ready.cfg, ready.state(), SID2)
    # Assert
    assert code == "unknown_session" and ready.sacct_argv() == []


def test_a_malformed_recorded_job_id_never_reaches_sacct(ready):  # noqa: F811
    # Arrange
    ready.seed_state("jobs", {SID: {"job_id": "1,2", "uid": ME, "gid": 1,
                                    "project_id": 7, "active": True,
                                    "submitted_at": 1}})  # fmt: skip
    # Act
    code = _code(jobs.job_status, ready.cfg, ready.state(), SID)
    # Assert
    assert code == "bad_job_id" and ready.sacct_argv() == []


def test_a_failing_sacct_is_reported_with_bounded_detail(ready):  # noqa: F811
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _batch())
    (ready.etc / "sacct-fail").write_text("E" * 5000)
    # Act
    exc = _raised(HelperError, jobs.job_status, ready.cfg, ready.state(), SID)
    # Assert
    assert exc.code == "sacct_failed" and len(str(exc)) <= 230


# -- sweep -------------------------------------------------------------------------


def test_sweep_removes_batch_scratch_after_an_hour_but_keeps_the_log(ready):  # noqa: F811
    # Arrange: the job has ended (squeue does not know it).
    jobs.submit(ready.cfg, ready.state(), _batch())
    sess = ready.sessions / SID
    with ready.state().locked() as data:
        submitted = data["jobs"][SID]["submitted_at"]
    # Act
    sweep(ready.cfg, ready.state(), now=submitted + SCRATCH_TTL + 1)
    # Assert
    assert (
        not (sess / "job").exists()
        and not (sess / "home").exists()
        and (sess / "log").exists()
    )


def test_sweep_keeps_a_batch_log_until_the_session_retention(ready):  # noqa: F811
    # Arrange
    jobs.submit(ready.cfg, ready.state(), _batch())
    with ready.state().locked() as data:
        submitted = data["jobs"][SID]["submitted_at"]
    # Act
    sweep(ready.cfg, ready.state(), now=submitted + LOG_TTL - 60)
    # Assert
    assert (ready.sessions / SID / "log").exists()


def _ended_session(host, *, submitted_at: float):
    sess = host.sessions / SID
    (sess / "home").mkdir(parents=True)
    (sess / "home" / "big").write_text("x")
    (sess / "log").write_text("log")
    host.seed_state("jobs", {SID: {"job_id": "4242", "uid": ME, "gid": 1,
                                   "project_id": 7, "active": False,
                                   "submitted_at": submitted_at}})  # fmt: skip
    return sess


def test_collect_moves_an_expired_session_into_the_trash_without_deleting(host):
    # Arrange: collect holds the state lock; it must only rename.
    _ended_session(host, submitted_at=1000.0)
    # Act
    collect(host.config(), host.state(), now=1000.0 + LOG_TTL + 1)
    # Assert
    trashed = list((host.sessions / TRASH).iterdir())
    assert [(p / "home" / "big").read_text() for p in trashed] == ["x"]


def test_collect_moves_expired_scratch_into_the_trash(host):
    # Arrange
    sess = _ended_session(host, submitted_at=1000.0)
    # Act
    collect(host.config(), host.state(), now=1000.0 + SCRATCH_TTL + 1)
    # Assert
    assert (
        not (sess / "home").exists()
        and len(list((host.sessions / TRASH).iterdir())) == 1
    )


def test_sweep_empties_the_trash_after_the_lock(host):
    # Arrange: includes a leftover from an interrupted sweep.
    _ended_session(host, submitted_at=1000.0)
    (host.sessions / TRASH).mkdir(mode=0o700)
    (host.sessions / TRASH / "leftover").mkdir()
    # Act
    sweep(host.config(), host.state(), now=1000.0 + LOG_TTL + 1)
    # Assert
    assert list((host.sessions / TRASH).iterdir()) == []


def test_sweep_unlinks_a_trashed_symlink_without_following_it(host, tmp_path):
    # Arrange
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "precious").write_text("x")
    (host.sessions / TRASH).mkdir(mode=0o700)
    os.symlink(keep, host.sessions / TRASH / "planted")
    # Act
    sweep(host.config(), host.state(), now=1000.0)
    # Assert
    assert (keep / "precious").exists()


def test_a_symlinked_trash_dir_is_refused(host, tmp_path):
    # Arrange
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.symlink(elsewhere, host.sessions / TRASH)
    # Act
    # Assert
    with pytest.raises(RuntimeError, match="trash"):
        sweep(host.config(), host.state(), now=1000.0)


# -- config ------------------------------------------------------------------------


def test_batch_caps_have_conservative_defaults(host):
    # Arrange
    data = host.config_dict()
    # Act
    caps = config_mod.parse(data).caps
    # Assert
    assert (caps.batch_max_cpus, caps.batch_max_mem_gb, caps.batch_max_time_min,
            caps.batch_max_per_uid, caps.batch_max_active,
            caps.batch_max_log_mb) == (2, 4, 30, 2, 8, 5)  # fmt: skip


@pytest.mark.parametrize(
    "caps",
    [{"batch_max_cpus": 0}, {"batch_max_time_min": "30"}, {"batch_max_active": True},
     {"batch_max_log_mb": 0}],
)  # fmt: skip
def test_bad_batch_caps_are_refused(host, caps):
    # Arrange
    data = host.config_dict(caps=caps)
    # Act
    # Assert
    with pytest.raises(config_mod.ConfigError):
        config_mod.parse(data)


def test_a_missing_sacct_binary_is_refused(host):
    # Arrange
    data = host.config_dict()
    del data["bin"]["sacct"]
    # Act
    # Assert
    with pytest.raises(config_mod.ConfigError, match="bin"):
        config_mod.parse(data)


# -- audit -------------------------------------------------------------------------


def test_the_audit_log_records_the_code_hash_not_the_code(host):
    # Arrange: uid 20001 has no account, so the submit fails after parsing.
    sock = _serve(host.config())
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        s.connect(str(sock))
        s.sendall(json.dumps(SUBMIT).encode() + b"\n")
        s.recv(65536)
    # Act
    row = json.loads((host.state_dir / "audit.log").read_text().splitlines()[-1])
    # Assert
    assert "MARKER" not in json.dumps(row) and row["request"]["code_bytes"] == len(CODE)
