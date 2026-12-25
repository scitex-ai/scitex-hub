"""Helper configuration: root-owned TOML that the hub can neither read-modify nor override.

Every value that decides WHAT a job may do (image, binds, uid range, caps)
lives here, never in a request. A missing or malformed key stops the helper
from starting (fail closed); there are no defaults for paths or ranges.
"""

from __future__ import annotations

import os
import re
import stat
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path("/etc/scitex-jupyter-helper/config.toml")

_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")


class ConfigError(Exception):
    """The configuration is missing, unsafe or invalid."""


@dataclass(frozen=True)
class Caps:
    max_cpus: int
    max_mem_gb: int
    max_time_min: int
    max_active: int
    max_per_uid: int
    max_pids: int
    max_relabel_entries: int = 200_000
    max_log_mb: int = 50
    max_file_mb: int = 4096
    # Batch jobs (short programs) have their own per-job caps and their own
    # concurrency pool, so an open JupyterLab never blocks a batch job and
    # vice versa. The per-job caps are further clamped to the global
    # max_cpus / max_mem_gb / max_time_min (jobs.submit).
    batch_max_cpus: int = 2
    batch_max_mem_gb: int = 4
    batch_max_time_min: int = 30
    batch_max_per_uid: int = 2
    batch_max_active: int = 8
    # A short program's log; jobs.submit uses it instead of max_log_mb.
    batch_max_log_mb: int = 5


@dataclass(frozen=True)
class Config:
    hub_uid: int
    hub_gid: int
    data_root: Path
    dataset_root: Path
    sessions_root: Path
    state_dir: Path
    sif_path: Path
    sif_sha256: str
    uid_min: int
    uid_max: int
    gid_min: int
    gid_max: int
    node: str
    partition: str
    caps: Caps
    bin: dict  # name -> absolute Path of the executables the helper runs
    etc_dir: Path = Path("/etc")
    # Peer uids served besides hub_uid: a hub whose terminal broker runs as
    # root (it must, to submit jobs as the user) is uid 0 on the socket.
    client_uids: tuple[int, ...] = ()
    # Optional: ensure_identity also creates <compute_home_root>/scitex-u<uid>
    # (0700, owned by the uid). Must be root-owned and not group/other-writable.
    compute_home_root: Path | None = None


BINARIES = (
    "sbatch",
    "scancel",
    "squeue",
    "sacct",
    "apptainer",
    "useradd",
    "groupadd",
    "passwd",
)


def _int(table: dict, key: str, low: int, high: int) -> int:
    value = table.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ConfigError(f"{key} must be an integer")
    if not low <= value <= high:
        raise ConfigError(f"{key} must be in [{low}, {high}]")
    return value


def _abs_path(table: dict, key: str) -> Path:
    value = table.get(key)
    if not isinstance(value, str) or not value.startswith("/") or "\0" in value:
        raise ConfigError(f"{key} must be an absolute path")
    path = Path(value)
    if ".." in path.parts:
        raise ConfigError(f"{key} must not contain '..'")
    return path


def _name(table: dict, key: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not _NAME_RE.match(value):
        raise ConfigError(f"{key} must be a SLURM node/partition name")
    return value


def _check_root_owned(path: Path, *, check_owner: bool) -> None:
    """The config must be root-owned and not writable by group or others."""
    if not check_owner:
        return
    st = path.stat()
    if st.st_uid != 0 or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise ConfigError(f"{path} must be owned by root and not group/other-writable")


def parse(data: dict) -> Config:
    """Validate a parsed TOML document into a :class:`Config`."""
    known = {
        "hub_uid", "hub_gid", "data_root", "dataset_root", "sessions_root",
        "state_dir", "sif_path", "sif_sha256", "uid_min", "uid_max", "gid_min",
        "gid_max", "node", "partition", "caps", "bin", "etc_dir",
        "client_uids", "compute_home_root",
    }  # fmt: skip
    unknown = set(data) - known
    if unknown:
        raise ConfigError(f"unknown keys: {sorted(unknown)}")
    hub_uid = _int(data, "hub_uid", 1, 2**31 - 1)
    uid_min = _int(data, "uid_min", 1000, 2**31 - 1)
    uid_max = _int(data, "uid_max", uid_min, 2**31 - 1)
    gid_min = _int(data, "gid_min", 1000, 2**31 - 1)
    gid_max = _int(data, "gid_max", gid_min, 2**31 - 1)
    if uid_min <= hub_uid <= uid_max:
        raise ConfigError("hub_uid must lie outside [uid_min, uid_max]")
    if not (uid_max < gid_min or gid_max < uid_min):
        raise ConfigError("the uid and project-gid ranges must not overlap")
    sha = data.get("sif_sha256")
    if not isinstance(sha, str) or not _SHA256_RE.match(sha):
        raise ConfigError("sif_sha256 must be 64 lowercase hex characters")
    caps_t = data.get("caps")
    if not isinstance(caps_t, dict):
        raise ConfigError("[caps] table is required")
    caps = Caps(
        max_cpus=_int(caps_t, "max_cpus", 1, 256),
        max_mem_gb=_int(caps_t, "max_mem_gb", 1, 4096),
        max_time_min=_int(caps_t, "max_time_min", 1, 7 * 24 * 60),
        max_active=_int(caps_t, "max_active", 1, 10_000),
        max_per_uid=_int(caps_t, "max_per_uid", 1, 100),
        max_pids=_int(caps_t, "max_pids", 64, 65536),
        **{
            k: _int(caps_t, k, lo, hi)
            for k, lo, hi in (
                ("max_relabel_entries", 1, 10_000_000),
                ("max_log_mb", 1, 10_240),
                ("max_file_mb", 1, 1_048_576),
                ("batch_max_cpus", 1, 256),
                ("batch_max_mem_gb", 1, 4096),
                ("batch_max_time_min", 1, 7 * 24 * 60),
                ("batch_max_per_uid", 1, 100),
                ("batch_max_active", 1, 10_000),
                ("batch_max_log_mb", 1, 10_240),
            )
            if k in caps_t
        },
    )
    client_uids = data.get("client_uids", [])
    if not isinstance(client_uids, list) or not all(
        isinstance(u, int) and not isinstance(u, bool) and 0 <= u < 2**31
        for u in client_uids
    ):
        raise ConfigError("client_uids must be a list of uids")
    if any(uid_min <= u <= uid_max for u in client_uids):
        raise ConfigError("client_uids must lie outside [uid_min, uid_max]")
    bin_t = data.get("bin")
    if not isinstance(bin_t, dict) or set(bin_t) != set(BINARIES):
        raise ConfigError(f"[bin] must name exactly: {', '.join(BINARIES)}")
    binaries = {name: _abs_path(bin_t, name) for name in BINARIES}
    return Config(
        hub_uid=hub_uid,
        hub_gid=_int(data, "hub_gid", 1, 2**31 - 1),
        data_root=_abs_path(data, "data_root"),
        dataset_root=_abs_path(data, "dataset_root"),
        sessions_root=_abs_path(data, "sessions_root"),
        state_dir=_abs_path(data, "state_dir"),
        sif_path=_abs_path(data, "sif_path"),
        sif_sha256=sha,
        uid_min=uid_min,
        uid_max=uid_max,
        gid_min=gid_min,
        gid_max=gid_max,
        node=_name(data, "node"),
        partition=_name(data, "partition"),
        caps=caps,
        bin=binaries,
        etc_dir=_abs_path(data, "etc_dir") if "etc_dir" in data else Path("/etc"),
        client_uids=tuple(client_uids),
        compute_home_root=(
            _abs_path(data, "compute_home_root") if "compute_home_root" in data else None
        ),
    )


def load(path: Path = DEFAULT_PATH, *, check_owner: bool | None = None) -> Config:
    """Read and validate the config file.

    ``check_owner`` defaults to True when running as root (production), so a
    config writable by anyone but root is refused.
    """
    if check_owner is None:
        check_owner = os.geteuid() == 0
    try:
        _check_root_owned(path, check_owner=check_owner)
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    return parse(data)
