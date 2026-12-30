"""What runs in a user's Workspace besides shells waiting at their prompt.

Asked before an unused Workspace is stopped to start on another image: a
shell left behind at its prompt loses nothing, anything else might. The
broker's PTYs show only ``srun``, so one job step lists the processes inside
the instance (which has its own PID namespace: only the Workspace's are
there). Background and detached programs count like a foreground one.

The answer is ``None`` when it could not be read; the caller then stops
nothing.
"""

from __future__ import annotations

import logging
import subprocess
from typing import Optional

logger = logging.getLogger(__name__)

#: The page and a run wait 15 s for the broker's answer.
TIMEOUT_SECONDS = 8

START, END = "@@SCITEX_PS@@", "@@SCITEX_PS_END@@"

#: One line per process of the user: ``/proc/<pid>/stat``, a tab, the
#: arguments separated by \x01. POSIX sh, so it needs nothing of the image.
PROBE = rf"""
echo "{START}"
for p in /proc/[0-9]*; do
    [ "$p" != "/proc/$$" ] && [ -O "$p" ] || continue
    stat=$(tr '\n\t' '  ' < "$p/stat") || continue
    printf '%s\t' "$stat"
    tr '\000\n\t' '\001  ' < "$p/cmdline"
    echo
done 2>/dev/null
echo "{END}"
"""

SHELLS = frozenset({"bash", "sh", "dash", "zsh", "fish", "ksh", "tcsh", "csh"})
#: The instance's own first process.
INSTANCE_INIT = frozenset({"appinit", "sinit", "apptainer", "starter", "starter-suid"})


def _is_waiting_shell(name: str, state: str, args: list[str]) -> bool:
    """A sleeping shell started without a script or ``-c``: ``bash -l``."""
    return (
        name in SHELLS
        and state == "S"
        and all(a.startswith("-") and "c" not in a for a in args[1:])
    )


def programs_in(listing: str) -> Optional[list[str]]:
    """The programs in :data:`PROBE`'s output, or ``None`` if it is not whole."""
    if START not in listing or END not in listing:
        return None
    found = []
    body = listing.split(START, 1)[1].split(END, 1)[0]
    for line in body.splitlines():
        stat, tab, cmdline = line.partition("\t")
        opened, closed = stat.find("("), stat.rfind(")")
        if not tab or opened < 0 or closed < 0:
            if line.strip():
                return None
            continue
        pid, name = stat[:opened].strip(), stat[opened + 1 : closed]
        state = stat[closed + 1 :].split()[0]
        if state == "Z" or (pid == "1" and name in INSTANCE_INIT):
            continue
        args = [a for a in cmdline.split("\x01") if a]
        if not _is_waiting_shell(name, state, args):
            found.append(name)
    return found


def running_programs(alloc) -> Optional[list[str]]:
    """The programs running in *alloc*'s instance; ``None``: not known."""
    from ..compute_user import as_compute_user
    from ..user_process_env import user_process_env

    if not alloc.job_id:
        return None
    command = [
        "srun",
        "--overlap",
        f"--jobid={alloc.job_id}",
        "apptainer",
        "exec",
        f"instance://{alloc.instance_name}",
        "/bin/sh",
        "-c",
        PROBE,
    ]
    home = alloc.host_user_dir if alloc.uid is not None else None
    try:
        # The markers, not the exit code, say whether it worked: the broker's
        # SIGCHLD handler may collect the child first.
        out = subprocess.run(
            as_compute_user(command, alloc.uid, alloc.gid, home),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            env=user_process_env(username=alloc.username),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Workspace job %s: programs not listed: %s", alloc.job_id, exc)
        return None
    programs = programs_in(out.stdout)
    if programs is None:
        logger.warning(
            "Workspace job %s: programs not listed: %s", alloc.job_id, out.stderr[-300:]
        )
    return programs


# EOF
