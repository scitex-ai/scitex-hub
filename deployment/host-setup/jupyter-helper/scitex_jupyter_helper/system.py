"""Run the few host programs the helper needs: absolute paths, argv lists, no shell.

Only executables named in the config's ``[bin]`` table can run. The child
gets a fixed minimal environment, so nothing from the helper's own
environment (or a caller's) leaks into ``sbatch`` or ``useradd``.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from .config import Config

TIMEOUT = 20
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "LC_ALL": "C"}


class HostCommandError(Exception):
    """A host program failed or could not run."""


@dataclass(frozen=True)
class Result:
    returncode: int
    stdout: str
    stderr: str


def run(cfg: Config, name: str, args: list[str], *, stdin: str | None = None) -> Result:
    if name not in cfg.bin:
        raise HostCommandError(f"{name} is not a configured binary")
    for arg in args:
        if not isinstance(arg, str) or "\0" in arg:
            raise HostCommandError("bad argument")
    try:
        proc = subprocess.run(
            [str(cfg.bin[name]), *args],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            env=dict(ENV),
            close_fds=True,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HostCommandError(f"{name}: {exc}") from exc
    return Result(proc.returncode, proc.stdout, proc.stderr)


def run_ok(cfg: Config, name: str, args: list[str], *, stdin: str | None = None) -> str:
    result = run(cfg, name, args, stdin=stdin)
    if result.returncode != 0:
        raise HostCommandError(
            f"{name} exited {result.returncode}: {result.stderr.strip()[:300]}"
        )
    return result.stdout
