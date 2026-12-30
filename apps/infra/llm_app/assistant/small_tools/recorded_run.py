"""Run one of the Hub's own analysis scripts, recorded, in a user's project.

The script is written into the project (``scripts/<name>``), so that the person
can read it, run it again and find it from a number. What runs is the Hub's own
copy under that name, never the project's file: the project belongs to a user,
and this process holds the project's Clew store. For the same reason nothing is
imported from the project (``-P``, no user site), its ``matplotlibrc`` is not
read (matplotlib is imported before the run enters the project), and a path that
leaves the project through a link is refused.

The run is bound to the project's own Clew store, as the starter run of a new
project is (``first_project_samples``). The user's SciTeX Workspace has no
address of that store, so a run there would not be recorded in it.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

PAYLOAD = Path(__file__).resolve().parent / "payload"
#: About 8 s on a free machine; a busy one took ten times as long.
TIMEOUT_SECONDS = 150
#: Files the run writes to; none of them may be a link out of the project.
WRITES = ("scripts", "results", "figures", "config")

LAUNCHER = """
import os, sys
import __main__
import matplotlib
matplotlib.use("Agg")
source, project, shown = sys.argv[1:4]
sys.path.append(os.path.dirname(source))  # its own helper, never the project's
os.chdir(project)
sys.argv = [shown, *sys.argv[4:]]
with open(source, encoding="utf-8") as f:
    code = compile(f.read(), shown, "exec")
__main__.__file__ = shown  # scitex-io saves beside the script it runs in
exec(code, __main__.__dict__)
"""


class RunFailed(Exception):
    """The run did not end as it should; the text is for the log only."""


def project_store(ctx):
    """The project's Clew store for the asking user, or None."""
    from django.http import HttpRequest
    from scitex_sdk.host import CapabilityUnavailable, store_access

    request = HttpRequest()
    request.user = ctx.user
    try:
        return store_access(request, ctx.project_ref)
    except CapabilityUnavailable as exc:
        logger.info("no Clew store for project %s: %s", ctx.project_ref, exc)
        return None


#: Files a script imports; they stand beside it, here and in the project.
HELPERS = {"compare_groups.py": ("compare_table.py",)}


def _leaves(root: Path, relative: str) -> bool:
    """Whether *relative* reaches outside *root* (through a link, or by name)."""
    return not (root / relative).resolve().is_relative_to(root.resolve())


def place_script(root: Path, name: str) -> Path:
    """The Hub's script as a file of the project, written over an older copy."""
    from apps.infra.hub_api._files import write_atomically

    target = root / "scripts" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    content = (PAYLOAD / name).read_bytes()
    if not target.is_file() or target.read_bytes() != content:
        write_atomically(target, content)
    return target


def run(root, name: str, arguments: list[str], store, *, mark: str) -> dict:
    """Run ``payload/<name>`` in the project *root*; the object it reports."""
    from apps.infra.project_app.services.first_project_samples import _run_env

    root = Path(root)
    if any(_leaves(root, part) for part in WRITES):
        raise RunFailed("a folder of the project is a link out of it")
    for helper in HELPERS.get(name, ()):
        place_script(root, helper)
    shown = place_script(root, name)
    env = _run_env(store)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    if store is None:
        env["SCITEX_CLEW_CAPTURE"] = "0"
    command = [sys.executable, "-P", "-c", LAUNCHER, str(PAYLOAD / name)]
    with tempfile.TemporaryDirectory(prefix="scitex-recorded-run-") as neutral:
        try:
            done = subprocess.run(
                [*command, str(root), str(shown), *arguments],
                cwd=neutral,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise RunFailed(f"{name} took longer than {TIMEOUT_SECONDS} s") from exc
    reported = [line for line in done.stdout.splitlines() if line.startswith(mark)]
    if done.returncode != 0 or not reported:
        output = (done.stdout + done.stderr)[-3000:]
        raise RunFailed(f"{name} ended with {done.returncode}: {output}")
    return json.loads(reported[-1][len(mark) :])


# EOF
