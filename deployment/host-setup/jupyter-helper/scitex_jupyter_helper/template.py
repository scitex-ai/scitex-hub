"""The ONE job script the helper ever submits; values are validated ids and fixed paths.

The script re-checks its own credentials before anything runs: if SLURM did
not give it exactly uid U, gid P and groups {P}, it exits 90 without starting
JupyterLab. Jupyter listens on a Unix socket inside the session dir, and the
container has no network (``--net --network none``).

The ``batch`` workload runs ``python3 -I /job/main.py`` in the same sandbox
instead of a server: the program is a root-owned file the helper wrote into
``<session>/job`` (bound read-only), so its text never enters this script.
No token and no socket dir exist for a batch job, and no session ``home`` is
bound: HOME and every per-user state dir point under ``/tmp/home``, which
``--containall`` places in Apptainer's own size-capped session tmpfs, so a
job cannot fill the host disk through a writable bind. ``--no-mount
hostfs,bind-paths,cwd`` also drops apptainer.conf's bind paths (e.g.
/run/munge) and the submit directory.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

from .bound_folder import first_command

IDENTITY_MISMATCH_EXIT = 90
CONTAINER_PROJECT = "/project"
CONTAINER_DATASETS = "/datasets"
CONTAINER_HOME = "/home/jovyan"
CONTAINER_RUN = "/run/jupyter"
CONTAINER_JOB = "/job"
JOB_FILE = "main.py"
SOCKET_NAME = "jupyter.sock"

#: A batch job's home: inside the container's own tmpfs (``--containall``
#: gives it a private /tmp in Apptainer's size-capped session dir).
BATCH_HOME = "/tmp/home"


def home_env(home: str) -> tuple[tuple[str, str], ...]:
    """Per-user state dirs under ``home``.

    Apptainer refuses to let --env override HOME, and --no-home leaves HOME
    pointing at the (unmounted, read-only) host home path. Every tool that
    writes per-user state is pointed at ``home`` instead (T0, 2026-12-04).
    """
    return (
        ("JUPYTER_CONFIG_DIR", f"{home}/.jupyter"),
        ("JUPYTER_DATA_DIR", f"{home}/.local/share/jupyter"),
        ("JUPYTER_RUNTIME_DIR", f"{home}/.local/share/jupyter/runtime"),
        ("IPYTHONDIR", f"{home}/.ipython"),
        ("MPLCONFIGDIR", f"{home}/.config/matplotlib"),
        ("XDG_CONFIG_HOME", f"{home}/.config"),
        ("XDG_CACHE_HOME", f"{home}/.cache"),
        ("XDG_DATA_HOME", f"{home}/.local/share"),
        ("PYTHONUSERBASE", f"{home}/.local"),
    )


HOME_ENV = home_env(CONTAINER_HOME)
BATCH_HOME_ENV = home_env(BATCH_HOME)


@dataclass(frozen=True)
class JobSpec:
    uid: int
    gid: int
    project_dir: Path
    project_folder: str  # its device:inode when the helper checked it
    dataset_root: Path
    session_dir: Path
    sif_path: Path
    apptainer: Path
    token: str | None  # None for batch: the batch job has no server to protect
    max_pids: int
    mode: str
    max_log_mb: int = 50
    max_file_mb: int = 4096
    workload: str = "jupyter"  # "jupyter" | "terminal" | "batch"


#: Extra JupyterLab options per workload: fixed text, nothing from the request.
#: "terminal" is the same sandboxed server with no kernel allowed (no spec
#: matches the sentinel name) and a terminal as its landing page.
WORKLOAD_ARGS = {
    "jupyter": (),
    "terminal": (
        # The allow-list only hides specs from the listing: get_kernel_spec
        # ignores it, so "python3" still started (dev e2e, 2026-12-05). An
        # unregistered default provisioner makes every spec without its own
        # provisioner stanza unavailable (NoSuchKernel), the native one included.
        "--KernelProvisionerFactory.default_provisioner_name=scitex-no-kernels",
        "--KernelSpecManager.allowed_kernelspecs=scitex-no-kernels",
        "--ServerApp.default_url=/lab/terminals/1",
    ),
}


#: The batch command: fixed text. ``-I`` ignores PYTHON* variables, the user
#: site dir and the script's dir on sys.path. HOME cannot be set by --env,
#: so a fixed shell line creates the tmpfs home and sets HOME before exec.
BATCH_PROGRAM = f"python3 -I {CONTAINER_JOB}/{JOB_FILE}"
BATCH_COMMAND = "/bin/sh -c " + shlex.quote(
    f"mkdir -p -m 700 {BATCH_HOME} && HOME={BATCH_HOME} exec {BATCH_PROGRAM}"
)
#: Host mounts a batch job never gets: the hostfs entries and apptainer.conf
#: "bind path" entries (e.g. /run/munge), and the submit directory.
BATCH_NO_MOUNT = "--no-mount hostfs,bind-paths,cwd"


def render(spec: JobSpec) -> str:
    q = shlex.quote
    if not 64 <= int(spec.max_pids) <= 65536:
        raise ValueError("max_pids out of range")
    if spec.mode not in ("rw", "ro"):
        raise ValueError("mode must be rw or ro")
    batch = spec.workload == "batch"
    if not batch and spec.workload not in WORKLOAD_ARGS:
        raise ValueError("unknown workload")
    if batch and spec.token is not None:
        raise ValueError("a batch job takes no token")
    if not batch and not spec.token:
        raise ValueError("an interactive session needs its token")
    sess = spec.session_dir
    binds = [
        f"{spec.project_dir}:{CONTAINER_PROJECT}:{spec.mode}",
        f"{spec.dataset_root}:{CONTAINER_DATASETS}:ro",
        *(
            [f"{sess / 'job'}:{CONTAINER_JOB}:ro"]
            if batch
            else [
                f"{sess / 'home'}:{CONTAINER_HOME}",
                f"{sess / 'run'}:{CONTAINER_RUN}",
            ]
        ),
    ]
    for bind in binds:
        if "," in bind:
            raise ValueError("bind path must not contain a comma")
    # The account's private group has the uid as gid (accounts.py).
    expected_groups = " ".join(str(g) for g in sorted({spec.gid, spec.uid}))
    lines = [
        "#!/bin/bash",
        "set -euo pipefail",
        "umask 007",
        # The log is capped: everything goes through head -c, which stops
        # writing at max_log_mb (review M3).
        f"exec > >(head -c {int(spec.max_log_mb) * 1024 * 1024} >>{q(str(sess / 'log'))}) 2>&1",
        'echo "scitex-jupyter: job ${SLURM_JOB_ID:-?} on $(hostname)'
        ' uid $(id -u) gid $(id -g) groups $(id -G)"',
        # SLURM adds the account's primary (private, memberless) group to the
        # requested --gid, so the job must hold exactly {P, U's private group}.
        f'if [ "$(id -u)" != "{spec.uid}" ] || [ "$(id -g)" != "{spec.gid}" ]'
        f' || [ "$(id -G | tr " " "\\n" | sort -n | tr "\\n" " ")" != "{expected_groups} " ]; then',
        '    echo "scitex-jupyter: IDENTITY MISMATCH, refusing to start"',
        f"    exit {IDENTITY_MISMATCH_EXIT}",
        "fi",
        # Process/thread cap for the job uid (kernel RLIMIT_NPROC; works unprivileged).
        # One session per uid, so this caps the whole session. No core dumps.
        # `ulimit -u N` sets soft and hard together; setting the hard limit first
        # fails with EINVAL whenever the inherited soft limit is above N.
        f"ulimit -u {int(spec.max_pids)}",
        "ulimit -Hc 0",
        # No single file may exceed max_file_mb (RLIMIT_FSIZE, 1 KiB blocks).
        f"ulimit -f {int(spec.max_file_mb) * 1024}",
    ]
    if not batch:
        lines.append(f"export APPTAINERENV_JUPYTER_TOKEN={q(spec.token)}")
    command = (
        [BATCH_COMMAND]
        if batch
        else [
            "jupyter lab --no-browser",
            f"--ServerApp.sock={CONTAINER_RUN}/{SOCKET_NAME}",
            "--ServerApp.sock_mode=0666",
            f"--ServerApp.root_dir={CONTAINER_PROJECT}",
            "--ServerApp.base_url=/",
            "--ServerApp.terminals_enabled=True",
            *WORKLOAD_ARGS[spec.workload],
        ]
    )
    lines.append(
        " ".join(
            [
                "exec",
                q(str(spec.apptainer)),
                "exec --containall --no-home --cleanenv --net --network none",
                *([BATCH_NO_MOUNT] if batch else []),
                f"--pwd {CONTAINER_PROJECT}",
                *[f"--bind {q(b)}" for b in binds],
                *[
                    f"--env {name}={value}"
                    for name, value in (BATCH_HOME_ENV if batch else HOME_ENV)
                ],
                f"--env SCITEX_DATASETS={CONTAINER_DATASETS}",
                q(str(spec.sif_path)),
                first_command(CONTAINER_PROJECT, spec.project_folder),
                *command,
            ]
        )
    )
    return "\n".join(lines) + "\n"
