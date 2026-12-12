"""Submit and cancel JupyterLab jobs: ``sbatch --uid=U --gid=P`` with the fixed template.

The hub names a service, a project id and a uid; everything else comes from
the helper's own config and records. ``cancel`` takes only a service id and
acts only on a job this helper submitted, after confirming in ``squeue`` that
the live job still has the recorded owner and name.
"""

from __future__ import annotations

import os
import re
import time

from . import sif, template
from .accounts import check_account
from .config import Config
from .errors import HelperError
from .state import State
from .system import run, run_ok

_JOB_ID_RE = re.compile(r"\A[0-9]{1,20}\Z")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def job_name(service_id: str) -> str:
    return f"scitex-jupyter-{service_id[:8]}"


def live_jobs(cfg: Config, job_ids: list[str]) -> dict[str, tuple[int, str]]:
    """``job_id -> (uid, name)`` for the given jobs that SLURM still knows."""
    if not job_ids:
        return {}
    result = run(
        cfg, "squeue", ["-h", "-o", "%i|%U|%j", "-j", ",".join(sorted(job_ids))]
    )
    if result.returncode != 0:
        if "invalid job id" not in result.stderr.lower():
            raise HelperError("squeue_failed", result.stderr.strip()[:200])
        if len(job_ids) > 1:
            # Some SLURM versions reject the WHOLE list when one id is purged
            # and print nothing, which would make every live job look gone
            # (re-review 2). Ask per id instead: an unknown id then only
            # means that one job is gone.
            live = {}
            for job_id in job_ids:
                live.update(live_jobs(cfg, [job_id]))
            return live
        return {}
    live = {}
    for line in result.stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) == 3 and parts[1].isdigit():
            live[parts[0]] = (int(parts[1]), parts[2])
    return live


def _submitted(data: dict) -> dict:
    """Active records that have a SLURM job (not a reservation still in sbatch)."""
    return {
        sid: r for sid, r in data["jobs"].items() if r.get("active") and r.get("job_id")
    }


def refresh_active(cfg: Config, state: State) -> None:
    """Mark recorded jobs that SLURM no longer knows as inactive.

    squeue (up to 20 s) runs WITHOUT the state lock, so a cancel never waits
    behind it (re-review): snapshot the job ids under the lock, ask SLURM,
    then apply under the lock only to records that still hold the same job.
    """
    with state.locked() as data:
        snapshot = {sid: r["job_id"] for sid, r in _submitted(data).items()}
    live = live_jobs(cfg, list(snapshot.values()))
    with state.locked() as data:
        for sid, job_id in snapshot.items():
            record = data["jobs"].get(sid)
            if (
                record is not None
                and record.get("job_id") == job_id
                and job_id not in live
            ):
                record["active"] = False


def active_project_ids(cfg: Config, state: State) -> set[int]:
    refresh_active(cfg, state)
    with state.locked() as data:
        return {r["project_id"] for r in data["jobs"].values() if r.get("active")}


def _mkdir_owned(
    parent_fd: int, name: str, uid: int, mode: int, gid: int | None = None
) -> int:
    """Create ``name`` under ``parent_fd`` owned by ``uid:gid`` (default the
    uid's private group); return its fd."""
    os.mkdir(name, 0o700, dir_fd=parent_fd)
    fd = os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
    os.fchown(fd, uid, uid if gid is None else gid)
    os.fchmod(fd, mode)
    return fd


def _make_session_dir(cfg: Config, service_id: str, uid: int):
    """``<sessions_root>/<sid>/{home,run,log}``, owned by the job uid's private group.

    The project group is not needed here: nothing in the session dir is
    shared. The log is ``uid:hub_gid 0640`` so the hub can read it.
    """
    root = os.open(cfg.sessions_root, _DIR_FLAGS)
    try:
        try:
            # Only the job uid and the hub group may traverse to the socket
            # (review L5): U:hub_gid 0710 on the session and run dirs.
            sess = _mkdir_owned(root, service_id, uid, 0o710, cfg.hub_gid)
        except FileExistsError:
            raise HelperError("session_exists", service_id) from None
        try:
            os.close(_mkdir_owned(sess, "home", uid, 0o700))
            os.close(_mkdir_owned(sess, "run", uid, 0o710, cfg.hub_gid))
            log = os.open(
                "log",
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o640,
                dir_fd=sess,
            )
            os.fchown(log, uid, cfg.hub_gid)
            os.fchmod(log, 0o640)
            os.close(log)
        finally:
            os.close(sess)
    finally:
        os.close(root)
    return cfg.sessions_root / service_id


def submit(cfg: Config, state: State, req: dict) -> dict:
    uid, sid = req["uid"], req["service_id"]
    caps = cfg.caps
    if not (
        1 <= req["cpus"] <= caps.max_cpus and 1 <= req["mem_gb"] <= caps.max_mem_gb
    ):
        raise HelperError("resources_over_cap")
    if not 1 <= req["time_min"] <= caps.max_time_min:
        raise HelperError("time_over_cap")
    check_account(cfg, uid)
    sif.verify(cfg)
    # The state lock is never held across squeue or sbatch (each up to 20 s),
    # so a cancel never waits behind a submit (re-review). A submit reserves
    # its session under the lock, runs squeue/sbatch unlocked, then records
    # the job id; a cancel that arrives meanwhile marks the reservation and
    # the submit scancels its own job before replying.
    with state.locked() as data:
        _submit_preconditions(data, req)
    refresh_active(cfg, state)
    with state.locked() as data:
        project = _submit_preconditions(data, req)
        active = [r for r in data["jobs"].values() if r.get("active")]
        if len(active) >= caps.max_active:
            raise HelperError("capacity_reached")
        if sum(1 for r in active if r["uid"] == uid) >= caps.max_per_uid:
            raise HelperError("per_uid_limit")
        gid = project["gid"]
        project_path = project["path"]
        data["jobs"][sid] = {
            "job_id": None,
            "uid": uid,
            "gid": gid,
            "project_id": req["project_id"],
            "workload": req.get("workload", "jupyter"),
            "active": True,
            "submitted_at": int(time.time()),
        }
    try:
        job_id = _sbatch(cfg, req, uid, gid, project_path, sid)
    except BaseException:
        with state.locked() as data:
            if (data["jobs"].get(sid) or {}).get("job_id") is None:
                data["jobs"].pop(sid, None)
        raise
    with state.locked() as data:
        record = data["jobs"][sid]
        record["job_id"] = job_id
        cancelled = bool(record.get("cancel_requested"))
    if cancelled:
        # The record stays active (with cancel_requested) until the scancel is
        # confirmed: if it fails, sweep and kill_all still see the job and the
        # sweep retries (re-review 2). Never inactive while the job may run.
        cancel(cfg, state, sid)
        raise HelperError("cancelled_during_submit", sid)
    sess = cfg.sessions_root / sid
    return {
        "job_id": job_id,
        "socket_path": str(sess / "run" / template.SOCKET_NAME),
        "log_path": str(sess / "log"),
    }


def _submit_preconditions(data: dict, req: dict) -> dict:
    uid, sid = req["uid"], req["service_id"]
    project = data["projects"].get(str(req["project_id"]))
    if project is None:
        raise HelperError("unknown_project", str(req["project_id"]))
    if str(uid) not in data["identities"]:
        raise HelperError("unknown_identity", str(uid))
    if sid in data["jobs"]:
        raise HelperError("session_exists", sid)
    return project


def _sbatch(
    cfg: Config, req: dict, uid: int, gid: int, project_path: str, sid: str
) -> str:
    """Create the session dir and submit; runs without the state lock."""
    caps = cfg.caps
    sess = _make_session_dir(cfg, sid, uid)
    script = template.render(
        template.JobSpec(
            uid=uid,
            gid=gid,
            project_dir=cfg.data_root.joinpath(*_rel_parts(cfg, project_path)),
            dataset_root=cfg.dataset_root,
            session_dir=sess,
            sif_path=cfg.sif_path,
            apptainer=cfg.bin["apptainer"],
            token=req["token"],
            max_pids=caps.max_pids,
            max_log_mb=caps.max_log_mb,
            max_file_mb=caps.max_file_mb,
            mode=req["mode"],
            workload=req.get("workload", "jupyter"),
        )
    )
    argv = [
        "--parsable",
        f"--uid={uid}",
        f"--gid={gid}",
        f"--nodelist={cfg.node}",
        f"--partition={cfg.partition}",
        "--nodes=1",
        "--ntasks=1",
        f"--cpus-per-task={req['cpus']}",
        f"--mem={req['mem_gb']}G",
        f"--time={req['time_min']}",
        f"--job-name={job_name(sid)}",
        f"--chdir={sess}",
        "--output=/dev/null",
    ]
    out = run_ok(cfg, "sbatch", argv, stdin=script)
    job_id = out.strip().split(";", 1)[0]
    if not _JOB_ID_RE.match(job_id):
        raise HelperError("sbatch_bad_reply")
    return job_id


def _rel_parts(cfg: Config, path: str) -> tuple[str, ...]:
    """The recorded project path, re-checked to lie strictly under data_root."""
    root = str(cfg.data_root).rstrip("/") + "/"
    if not path.startswith(root):
        raise HelperError("project_path_outside_root")
    parts = tuple(path[len(root) :].split("/"))
    if (
        len(parts) != 3
        or parts[1] != "proj"
        or any(p in ("", ".", "..") for p in parts)
    ):
        raise HelperError("project_path_outside_root")
    return parts


def cancel(cfg: Config, state: State, service_id: str) -> dict:
    with state.locked() as data:
        record = data["jobs"].get(service_id)
        if record is None:
            raise HelperError("unknown_session", service_id)
        record["cancel_requested"] = True
        if record.get("job_id") is None:
            # Still in sbatch: the submit sees this mark and cancels its own
            # job before replying; if that scancel fails, the record stays
            # active and the sweep retries it.
            return {"job_id": None, "was_live": False, "cancelled_during_submit": True}
        live = live_jobs(cfg, [record["job_id"]]).get(record["job_id"])
        if live is not None:
            if live != (record["uid"], job_name(service_id)):
                raise HelperError("job_identity_mismatch", record["job_id"])
            run_ok(cfg, "scancel", [record["job_id"]])
        record["active"] = False
    return {"job_id": record["job_id"], "was_live": live is not None}


def kill_all(cfg: Config, state: State) -> dict:
    """Kill switch: scancel every live job this helper submitted.

    Only recorded jobs are touched, and each one only after squeue confirms
    its owner and name still match the record (as in :func:`cancel`). A
    mismatch is reported, not cancelled. Available to the hub (verb
    ``kill_all``) and to root on the host (``scitex-jupyter-helper kill-all``).
    """
    cancelled, mismatched = [], []
    with state.locked() as data:
        for record in data["jobs"].values():
            if record.get("active") and record.get("job_id") is None:
                record["cancel_requested"] = True  # in sbatch: the submit cancels it
        active = _submitted(data)
        live = live_jobs(cfg, [r["job_id"] for r in active.values()])
        for sid, record in active.items():
            found = live.get(record["job_id"])
            if found is None:
                record["active"] = False
            elif found != (record["uid"], job_name(sid)):
                mismatched.append(record["job_id"])
            else:
                run_ok(cfg, "scancel", [record["job_id"]])
                record["active"] = False
                cancelled.append(record["job_id"])
    return {"cancelled": sorted(cancelled), "mismatched": sorted(mismatched)}


def retry_requested_cancels(cfg: Config, state: State) -> list[str]:
    """Re-cancel every job whose cancel was requested but not confirmed (the
    record is still active). Run by the sweep timer; returns the retried ids."""
    with state.locked() as data:
        pending = [sid for sid, r in data["jobs"].items()
                   if r.get("active") and r.get("cancel_requested") and r.get("job_id")]  # fmt: skip
    for sid in pending:
        try:
            cancel(cfg, state, sid)
        except Exception:  # retried on the next sweep; the record stays active
            continue
    return pending
