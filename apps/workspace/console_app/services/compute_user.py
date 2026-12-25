"""Per-user POSIX identity on the SLURM compute nodes (pure helpers, no ORM).

The broker runs as root; without these every user's job ran as uid 0 and
could read every other user's data. Here we derive what a job may see
(the user's own home plus a per-job scratch) and how it is submitted
(``sbatch --uid/--gid``, shells dropped via ``setpriv``).
"""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

# Dedicated range for compute uids (gid == uid). The host helper's
# uid_min/uid_max must cover it, and nothing else on the host may live in it.
COMPUTE_UID_MIN = int(
    os.environ.get("SCITEX_HUB_COMPUTE_UID_MIN")
    or os.environ.get("SCITEX_HUB_COMPUTE_UID_BASE")
    or "20000"
)
COMPUTE_UID_MAX = int(os.environ.get("SCITEX_HUB_COMPUTE_UID_MAX") or "59999")
#: Deprecated name of COMPUTE_UID_MIN.
COMPUTE_UID_BASE = COMPUTE_UID_MIN
COMPUTE_HOME_ROOT = Path(
    os.environ.get("SCITEX_HUB_COMPUTE_HOME_ROOT", "/storage/cool/users")
)
# Node-local; each job gets its own 0700 directory under it.
COMPUTE_SCRATCH_ROOT = Path(os.environ.get("SCITEX_HUB_COMPUTE_SCRATCH_ROOT", "/tmp"))
COMPUTE_NODES = [
    n.strip()
    for n in os.environ.get(
        "SCITEX_HUB_COMPUTE_NODES", "compute-01,compute-02,compute-03,compute-04"
    ).split(",")
    if n.strip()
]
COMPUTE_SLURM_ACCOUNT = os.environ.get("SCITEX_HUB_COMPUTE_SLURM_ACCOUNT", "scitex")

# useradd's default NAME_REGEX; anything else would need --badname on the nodes.
_POSIX_USERNAME = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


def validate_posix_username(username: str) -> str:
    if not _POSIX_USERNAME.match(username or ""):
        raise ValueError(
            f"{username!r} is not a valid POSIX username for the compute nodes"
        )
    return username


def is_hub_compute_uid(uid: int) -> bool:
    """True only for hub-issued uids; billing must skip root and system users."""
    return uid >= COMPUTE_UID_BASE


def broker_is_root() -> bool:
    return os.geteuid() == 0


def compute_home(uid: int) -> Path:
    """The private home of compute uid ``uid``, keyed by the account, never by a
    hub username (a username can be signed up again after deletion; a uid is
    never issued twice)."""
    if isinstance(uid, bool) or not isinstance(uid, int) or uid < COMPUTE_UID_MIN:
        raise ValueError(f"{uid!r} is not a hub compute uid")
    return COMPUTE_HOME_ROOT / f"scitex-u{uid}"


def job_scratch_dir(username: str, allocation_id: str) -> Path:
    tag = re.sub(r"[^A-Za-z0-9]", "", allocation_id)[:12]
    return COMPUTE_SCRATCH_ROOT / f"scitex-{validate_posix_username(username)}-{tag}"


def with_sbatch_identity(
    cmd: list[str], uid: int | None, gid: int | None, as_root: bool | None = None
) -> list[str]:
    """Insert ``--uid/--gid`` after ``sbatch``; only root may submit as another user."""
    if uid is None or gid is None:
        return list(cmd)
    if not (broker_is_root() if as_root is None else as_root):
        return list(cmd)
    return [cmd[0], f"--uid={uid}", f"--gid={gid}", *cmd[1:]]


def as_compute_user(
    cmd: list[str], uid: int | None, gid: int | None, home: Path | None = None
) -> list[str]:
    """Run an ``srun --overlap`` attach to the user's job AS the job's owner.

    The privilege drop happens before ``srun``: SLURM refuses a step that root
    creates in another user's job, and the step (and apptainer, whose
    instances are per uid) must run as the owner anyway. ``HOME`` is the
    private compute home the job started the instance with; the step starts
    there instead of in the broker's directory.
    """
    if uid is None or gid is None or "apptainer" not in cmd:
        return list(cmd)
    drop = ["setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups"]
    if home is None:
        return [*drop, *cmd]
    cmd = list(cmd)
    if cmd and cmd[0] == "srun":
        cmd = [cmd[0], f"--chdir={home}", *cmd[1:]]
    return [*drop, "env", f"HOME={home}", *cmd]


def instance_bind_sources(script: str) -> list[str]:
    """Host paths passed to ``--home``/``--bind`` in an instance start script."""
    for line in script.splitlines():
        if line.startswith("apptainer instance start "):
            tokens = shlex.split(line)
            return [
                tokens[i + 1].split(":", 1)[0]
                for i, tok in enumerate(tokens[:-1])
                if tok in ("--home", "--bind", "-B")
            ]
    return []


def is_within(path: str, root: Path) -> bool:
    try:
        Path(path).resolve(strict=False).relative_to(root.resolve(strict=False))
        return True
    except ValueError:
        return False


def foreign_user_data_binds(
    script: str,
    uid: int,
    own: Path | None = None,
    data_roots: list[Path] | tuple = (),
) -> list[str]:
    """Bind sources that are another owner's: under the compute homes root but
    not this uid's home, or under one of the Hub's data roots (*data_roots*:
    the users and the organizations root) but not inside *own*, the owner's
    own folder there (``None``: nothing there is the owner's)."""
    home = compute_home(uid)

    def foreign(src: str) -> bool:
        if is_within(src, COMPUTE_HOME_ROOT) and not is_within(src, home):
            return True
        if not any(is_within(src, Path(root)) for root in data_roots):
            return False
        return own is None or not is_within(src, Path(own))

    return [src for src in instance_bind_sources(script) if foreign(src)]


def wrap_script_with_dirs(
    script: str, dirs: list[Path], home: Path | None = None
) -> str:
    """Point HOME at the private compute home and create the user's own bind
    sources (as the job's uid) before the instance starts.

    The compute account has no home of its own (``/nonexistent``), and
    apptainer keeps its instance state under ``$HOME``; it also refuses a bind
    whose source is missing. Only paths inside the private home are created.

    That home has no dotfiles of its own: without the links a terminal there read
    nothing of ``~/proj/dotfiles``, which the person edits and the Hub writes. A
    file that is there stays, and a failed link never stops the start.
    """
    lines = ""
    if home is not None:
        from ..views.terminal.dotfiles import HOME_LINKS

        lines = f"export HOME={shlex.quote(str(home))}\n"
        lines += "".join(
            f'[ -e "$HOME/{name}" ] || [ -L "$HOME/{name}" ] || '
            f'ln -s "proj/dotfiles/{source}" "$HOME/{name}" || true\n'
            for name, source in HOME_LINKS.items()
        )
    lines += "".join(f"mkdir -p -m 700 -- {shlex.quote(str(d))}\n" for d in dirs)
    return script.replace("set -e\n", "set -e\n" + lines, 1) if lines else script


def provision_commands(
    username: str, uid: int, gid: int, nodes: list[str] | None = None
) -> list[list[str]]:
    """argv lists that create the compute account on every node, plus its home.

    Least privilege, the same account the host helper creates: ``scitex-u<uid>``,
    no login shell, locked password, no home but the private compute home, no
    supplementary group, the hub user recorded in the comment. A uid or gid
    already held by anything else stops the script (fail closed); it never
    adopts an existing account. No SLURM association is created: the hosts do
    not enforce associations, and none is needed to run a job.
    """
    validate_posix_username(username)
    if uid != gid:
        raise ValueError("a compute account's gid must equal its uid")
    name = f"scitex-u{uid}"
    home = shlex.quote(str(compute_home(uid)))
    comment = f"scitex-hub compute uid ({username})"
    expected = shlex.quote(f"{name}:{comment}")
    node_script = (
        "set -e; "
        f"u=$(getent passwd {uid} | cut -d: -f1,5); "
        f'if [ -n "$u" ] && [ "$u" != {expected} ]; '
        f'then echo "uid {uid} is taken: $u" >&2; exit 3; fi; '
        f"g=$(getent group {gid} | cut -d: -f1); "
        f'if [ -n "$g" ] && [ "$g" != {name} ]; '
        f'then echo "gid {gid} is taken: $g" >&2; exit 3; fi; '
        f'[ -n "$g" ] || sudo groupadd --system -g {gid} {name}; '
        f'[ -n "$u" ] || sudo useradd --system -u {uid} -g {gid} -M '
        f"-d /nonexistent -s /usr/sbin/nologin -c {shlex.quote(comment)} {name}; "
        f"sudo passwd -l {name} >/dev/null"
    )
    cmds = [["ssh", node, node_script] for node in (nodes or COMPUTE_NODES)]
    controller = (nodes or COMPUTE_NODES)[0]
    cmds.append(["ssh", controller, f"sudo install -d -m 700 -o {uid} -g {gid} {home}"])
    return cmds
