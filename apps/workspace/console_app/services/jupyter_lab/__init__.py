"""Project JupyterLab: a SLURM job per project, reached through the hub proxy.

See docs/PROJECT_JUPYTER.md for the design and the security model.

* ``_settings``  ``SCITEX_HUB_JUPYTER_*`` (NODE, BIND_IP, PYTHON required)
* ``_launch``    ``sbatch`` on the pinned node, per-service token
* ``_status``    honest status (SLURM RUNNING + health probe), stop
* ``_access``    owner/member check and the only place a target is chosen
* ``_proxy_http`` / ``_proxy_ws``  the authenticated, project-scoped proxy

Kept apart from ``services/jupyter`` (notebook execution helpers), which
imports nbconvert at package import time.
"""

from ._access import SERVICE_TYPE, has_project_access
from ._launch import start_jupyter
from ._settings import JupyterNotConfigured, JupyterSettings, load_settings
from ._status import refresh_status, stop_service

__all__ = [
    "SERVICE_TYPE",
    "JupyterNotConfigured",
    "JupyterSettings",
    "has_project_access",
    "load_settings",
    "refresh_status",
    "start_jupyter",
    "stop_service",
]
