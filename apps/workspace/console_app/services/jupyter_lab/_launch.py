"""Start a project's JupyterLab: refused unless it runs isolated (fail closed).

The previous launcher submitted ``sbatch`` from the hub with the job script on
stdin. On a non-root hub (prod runs as uid 1000, which owns every tenant's
data) ``--uid`` cannot be passed, so the job ran as the hub's own uid: a
notebook could read and change all users' data. That launcher is removed,
not switched off, so no setting can bring it back.

A JupyterLab now starts only through the isolated launcher
(:func:`._isolation.require_isolated_launcher`): the user's own compute uid
(``>= COMPUTE_UID_BASE``), host Apptainer with ``--containall --no-home
--cleanenv``, submitted by a privileged host helper that renders a fixed job
script (``_isolated.IsolatedLauncher``). Without a configured, healthy
helper and a separate notebook domain, every start is refused before
anything is written or submitted.

Design: scitex-hub GITIGNORED/design/jupyter-isolation-20261204.md (cards
``hub-jupyter-per-user-uid-isolation-20261203``, ``hub-jupyter-own-origin-20261203``).
"""

from __future__ import annotations

from apps.workspace.console_app.models import ProjectService

from ._isolation import require_isolated_identity, require_isolated_launcher
from ._settings import load_settings


def start_jupyter(
    user, project, *, as_root: bool | None = None, workload: str = "jupyter"
) -> ProjectService:
    """Start a JupyterLab for ``user`` in ``project``, or raise ``ValidationError``.

    The order puts the checks without side effects first: settings, then the
    isolated launcher, and only then the compute identity (which allocates a
    uid row on first use). A refusal leaves no service row and submits nothing.

    ``as_root`` is accepted for the caller's signature and ignored: the hub
    never submits a JupyterLab job itself, root or not.
    """
    from ..compute_identity import get_or_allocate_compute_identity

    load_settings()
    launcher = require_isolated_launcher()
    identity = get_or_allocate_compute_identity(user)
    require_isolated_identity(identity.uid)
    return launcher.start(user, project, identity, workload=workload)
