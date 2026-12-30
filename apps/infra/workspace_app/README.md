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
| Idle pause | automatic | the broker's IdleReaper stops it after `SCITEX_HUB_INTERACTIVE_IDLE_STOP_MINUTES` (default 30) without activity, also when no terminal is open. Terminal input and output count, and so do the Hub's own runs in it (AI pane tools, a compile), stamped on the allocation's `WorkloadSession.tool_active_at` while they go on (`console_app/services/workspace_activity.py`) |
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

## Files: the Hub's folder, writable by the owner's compute uid only

The Workspace's `HOME` is the private compute home (`SCITEX_HUB_COMPUTE_HOME_ROOT/scitex-u<uid>`, `0700`); its
projects are the Hub's own folder, a person's `<users root>/<user>/proj` or an organisation's
`<orgs root>/<org>/proj`, bound read-write at `/home/<owner>/proj`. That folder belongs to the owner's compute group
(operator ruling 2026-12-22, uid 3522 1a): roots `0711`, folders `2770` setgid with the compute group, the Hub's files
group = owner bits, the compute uid's own files untouched; the Hub writes with umask `002`. `manage.py
migrate_user_data --apply` relabels the tree once; each start or attach only checks and repairs the folder's top and
its `proj/` (no tree walk), and refuses a large folder that was never migrated. Where the data lives (`config.data_roots`), the modes and why, and `manage.py migrate_user_data`, which moves
the data out of anyone's home: [assistant-container-tools.md](../../../docs/development/assistant-container-tools.md),
"Where user data lives".

## Models

- `UserWorkspace`: when the user last started/stopped their environment (`delete/` removes it).

<!-- EOF -->
