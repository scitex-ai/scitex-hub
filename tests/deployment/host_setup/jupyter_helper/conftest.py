"""Fixtures for the root JupyterLab helper, runnable without root.

No patching. The host programs (useradd, groupadd, passwd, sbatch, squeue,
scancel, sacct) are small scripts that really edit a scratch etc dir and log their
calls; the helper runs them exactly as it runs the real ones (absolute paths,
fixed environment). Ids are chosen so every chown targets the test's own uid
or gid, which a non-root process may do.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

HELPER_DIR = (
    Path(__file__).resolve().parents[4] / "deployment/host-setup/jupyter-helper"
)
if str(HELPER_DIR) not in sys.path:
    sys.path.insert(0, str(HELPER_DIR))

from scitex_jupyter_helper import config as config_mod  # noqa: E402
from scitex_jupyter_helper.state import State  # noqa: E402

ME = os.getuid()
MY_GID = os.getgid()
FAKE_HUB_UID = 999  # never a real file owner in these tests

FAKES = {
    "groupadd": r"""
gid=""; name=""
while [ $# -gt 0 ]; do case "$1" in -g) gid="$2"; shift 2;; --system) shift;; *) name="$1"; shift;; esac; done
echo "groupadd $gid $name" >> "@LOG@/calls"
echo "$name:x:$gid:" >> "@ETC@/group"
""",
    "useradd": r"""
uid=""; gid=""; home=""; shell=""; name=""; comment=""
while [ $# -gt 0 ]; do case "$1" in -u) uid="$2"; shift 2;; -g) gid="$2"; shift 2;;
 -d) home="$2"; shift 2;; -s) shell="$2"; shift 2;; -c) comment="$2"; shift 2;; --system|-M) shift;; *) name="$1"; shift;; esac; done
echo "useradd $uid $name" >> "@LOG@/calls"
echo "$name:x:$uid:$gid:$comment:$home:$shell" >> "@ETC@/passwd"
""",
    "passwd": r"""
if [ "$1" = "-l" ]; then echo "$2" >> "@ETC@/locked"; echo "passwd -l $2" >> "@LOG@/calls"; exit 0; fi
if [ "$1" = "-S" ]; then if grep -qx "$2" "@ETC@/locked" 2>/dev/null; then echo "$2 L"; else echo "$2 P"; fi; exit 0; fi
exit 1
""",
    "sbatch": r"""
n=$(ls "@LOG@" | grep -c '^sbatch-' || true)
printf '%s\n' "$@" > "@LOG@/sbatch-$n.argv"
cat > "@LOG@/sbatch-$n.stdin"
if [ -e "@LOG@/slow-sbatch" ]; then sleep "$(cat "@LOG@/slow-sbatch")"; fi
if [ -e "@LOG@/sbatch-fail" ]; then echo "sbatch: error: refused" >&2; exit 1; fi
cat "@LOG@/sbatch-reply" 2>/dev/null || echo "4242"
""",
    "squeue": r"""
ids=""
while [ $# -gt 0 ]; do case "$1" in -j) ids="$2"; shift 2;; *) shift;; esac; done
[ -e "@ETC@/squeue" ] || exit 0
if [ -e "@ETC@/squeue-strict" ]; then
  # Like some SLURM versions: one unknown id in -j rejects the whole list.
  IFS=','; for id in $ids; do
    grep -q "^$id|" "@ETC@/squeue" || { echo "slurm_load_jobs error: Invalid job id specified" >&2; exit 1; }
  done
fi
IFS=','; for id in $ids; do grep "^$id|" "@ETC@/squeue" || true; done
""",
    "scancel": r"""
echo "scancel $*" >> "@LOG@/calls"
if [ -e "@LOG@/scancel-fail" ]; then echo "scancel: error: refused" >&2; exit 1; fi
""",
    "sacct": r"""
printf '%s\n' "$@" > "@LOG@/sacct.argv"
jid=""
while [ $# -gt 0 ]; do case "$1" in -j) jid="$2"; shift 2;; *) shift;; esac; done
if [ -e "@ETC@/sacct-fail" ]; then cat "@ETC@/sacct-fail" >&2; exit 1; fi
cat "@ETC@/sacct-$jid" 2>/dev/null || true
""",
    "apptainer": "exit 0\n",
}


class Host:
    """A scratch host: etc dir, data root, sessions root, fake binaries."""

    def __init__(self, root: Path):
        self.root = root
        self.etc = root / "etc"
        self.log = root / "log"
        self.bin = root / "bin"
        self.data = root / "data" / "users"
        self.datasets = root / "datasets"
        self.sessions = root / "sessions"
        self.state_dir = root / "state"
        for d in (
            self.etc,
            self.log,
            self.bin,
            self.data,
            self.datasets,
            self.sessions,
        ):
            d.mkdir(parents=True)
        (self.etc / "passwd").write_text("root:x:0:0::/root:/bin/bash\n")
        (self.etc / "group").write_text("root:x:0:\n")
        (self.etc / "subuid").write_text("someone:231072:65536\n")
        (self.etc / "subgid").write_text("someone:231072:65536\n")
        for name, body in FAKES.items():
            path = self.bin / name
            text = body.replace("@ETC@", str(self.etc)).replace("@LOG@", str(self.log))
            path.write_text("#!/bin/bash\nset -u\n" + text)
            path.chmod(0o755)
        self.sif = root / "jupyter.sif"
        self.sif.write_bytes(b"SIF-TEST-IMAGE")

    def calls(self) -> list[str]:
        path = self.log / "calls"
        return path.read_text().splitlines() if path.exists() else []

    def sbatch(self, n: int = 0) -> tuple[list[str], str]:
        argv = (self.log / f"sbatch-{n}.argv").read_text().splitlines()
        return argv, (self.log / f"sbatch-{n}.stdin").read_text()

    def sbatch_count(self) -> int:
        return len(list(self.log.glob("sbatch-*.argv")))

    def set_sacct(self, job_id: str, text: str) -> None:
        (self.etc / f"sacct-{job_id}").write_text(text)

    def sacct_argv(self) -> list[str]:
        path = self.log / "sacct.argv"
        return path.read_text().splitlines() if path.exists() else []

    def set_squeue(self, rows: list[tuple[str, int, str]]) -> None:
        (self.etc / "squeue").write_text("".join(f"{i}|{u}|{n}\n" for i, u, n in rows))

    def add_passwd(self, line: str) -> None:
        with open(self.etc / "passwd", "a") as fh:
            fh.write(line + "\n")

    def add_group(self, line: str) -> None:
        with open(self.etc / "group", "a") as fh:
            fh.write(line + "\n")

    def make_project(self, owner: str, slug: str) -> Path:
        path = self.data / owner / "proj" / slug
        path.mkdir(parents=True)
        return path

    def project_record(self, owner: str, slug: str, gid: int) -> dict:
        """What ``ensure_project`` records for a checked folder."""
        path = self.data / owner / "proj" / slug
        st = path.stat()
        return {"gid": gid, "path": str(path), "folder": f"{st.st_dev}:{st.st_ino}"}

    def config_dict(self, **overrides) -> dict:
        data = {
            "hub_uid": ME,
            "hub_gid": MY_GID,
            "data_root": str(self.data),
            "dataset_root": str(self.datasets),
            "sessions_root": str(self.sessions),
            "state_dir": str(self.state_dir),
            "sif_path": str(self.sif),
            "sif_sha256": hashlib.sha256(self.sif.read_bytes()).hexdigest(),
            "uid_min": 20000,
            "uid_max": 999_999,
            "gid_min": 1_000_000,
            "gid_max": 1_999_999,
            "node": "node01",
            "partition": "express",
            "etc_dir": str(self.etc),
            "caps": {
                "max_cpus": 4,
                "max_mem_gb": 8,
                "max_time_min": 120,
                "max_active": 3,
                "max_per_uid": 1,
                "max_pids": 256,
            },
            "bin": {name: str(self.bin / name) for name in config_mod.BINARIES},
        }
        for key, value in overrides.items():
            if key == "caps":
                data["caps"].update(value)
            else:
                data[key] = value
        return data

    def config(self, **overrides) -> config_mod.Config:
        return config_mod.parse(self.config_dict(**overrides))

    def state(self) -> State:
        return State(self.state_dir)

    def seed_state(self, name: str, records: dict) -> None:
        self.state_dir.mkdir(exist_ok=True)
        (self.state_dir / f"{name}.json").write_text(json.dumps(records))


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


@pytest.fixture
def uid_is_a_group():
    """Skip unless the test's own uid is also one of its group ids.

    The helper gives a job's files to the job uid's same-numbered group
    (``os.fchown(fd, -1, uid)``), as useradd's user-private groups do. Here the
    job uid is the test's own uid, and a non-root process may only chown to a
    group it belongs to. That holds on CI and most workstations (uid 1000, group
    1000), but not on hosts whose accounts share one primary group (e.g. HPC
    centres), where those chowns fail with EPERM.
    """
    if ME not in os.getgroups() and ME != os.getegid():
        pytest.skip(
            f"uid {ME} is not one of this account's group ids; the helper chowns "
            "job files to the job uid's same-numbered group, which only root or a "
            "member may do"
        )
