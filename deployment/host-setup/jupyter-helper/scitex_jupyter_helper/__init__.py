"""scitex-jupyter-helper: the only path that submits project JupyterLab jobs.

A small root service on the SLURM host. The hub (in a container, uid 1000)
asks over a Unix socket: "submit the fixed JupyterLab job for project P as
compute uid U". The helper validates every input against its own root-owned
config and records, then runs ``sbatch --uid=U --gid=P``. The job runs host
Apptainer ``--containall --no-home --cleanenv --net --network none`` and binds
only that project and the read-only datasets.

Stdlib only (no third-party imports), so the root process has no dependency
tree to audit. Design: scitex-hub GITIGNORED/design/jupyter-isolation-20261204.md.
"""

__version__ = "0.1.0"
