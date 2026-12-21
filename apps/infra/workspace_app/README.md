# Workspace App

The workspace shell (SPA modules) and the **SciTeX Workspace page** (`/apps/workspace/dashboard/`), where a signed-in user
manages their own computing environment.

## The computing environment

A user's environment is the allocation their project terminal runs in: one SLURM job per user, running the SciTeX
Apptainer image under the user's own compute uid, with their projects mounted. The terminal broker
(`console_app/services/terminal_broker`) owns it. There is no Docker container per user and the web process never
runs user code.

In the UI it is called **SciTeX Workspace** (Japanese: SciTeX Workspace（作業環境）), the name the operator approved
on 2026-12-22. Code identifiers (`workspace_app`, `UserWorkspace`, `stop_allocation`, ...) keep their names.

| Step | Page control / route | What happens |
|---|---|---|
| Start | `POST start/` (project picker) | broker `env_start`: the allocation boots in the background; the page polls `api/status/` |
| Run | the project terminal; programs: `compute.jobs.create` (`POST /api/v1/compute/jobs`) | terminal shells attach to the allocation; a compute job is a separate isolated batch job, metered per job |
| Idle pause | automatic | the broker's IdleReaper stops it after `SCITEX_HUB_INTERACTIVE_IDLE_STOP_MINUTES` (default 30) without activity, also when no terminal is open |
| Resume | `POST start/` | a fresh allocation; files are kept |
| Stop | `POST stop/` | broker `env_stop`: the job is cancelled, including a job the broker lost track of |
| Delete | `POST delete/` | stop, release every job of the user, and drop the `UserWorkspace` record; project files are kept |

`POST api/exec/` answers **410** with a pointer to `compute.jobs.create`. Why that and not a new "run in my
workspace" endpoint: running a command from a program is already a leaf-defined operation (scitex-hpc declares
`compute.jobs.*`), opted in per server through `SCITEX_API_ENABLED_OPERATIONS` (default deny), isolated per user
(own uid, no network, read-only code, caps) and debited per job to the calling key. A second path into the
interactive allocation would duplicate that without the metering or the batch caps.

Every action takes the user from the request (`services/environment.py`); a failure shows fixed wording and the
broker's detail is logged only.

## Models

- `UserWorkspace`: when the user last started/stopped their environment (`delete/` removes it).

<!-- EOF -->
