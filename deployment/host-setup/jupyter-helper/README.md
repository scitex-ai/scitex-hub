# scitex-jupyter-helper

The only path that submits project JupyterLab jobs. It is a small root service on the SLURM host:

- The hub (in a container, uid 1000) connects over `/run/scitex-jupyter-helper/helper.sock`.
- The socket is `root:<hub_gid>` mode 0660, so only the hub's group can connect (connecting to a Unix socket needs write permission).
- The helper then serves only the configured `hub_uid`, which it checks with `SO_PEERCRED`.
- Every request is written to the audit log before the reply is sent.
- Every value that decides what a job may do lives in the root-owned `/etc/scitex-jupyter-helper/config.toml`: image and checksum, binds, uid and gid ranges, node, caps.
- Requests carry only ids and validated values. The one exception is a batch job's program text, which is written to a file and never interpreted by the helper or a shell.

Design and threat model: scitex-hub `GITIGNORED/design/jupyter-isolation-20261204.md`.

## Verbs (one JSON object per connection)

| verb | fields | effect |
|---|---|---|
| `health` | none | helper version; whether the SIF matches its pinned sha256 |
| `ensure_identity` | `uid`, `hub_username` | creates or verifies `scitex-u<uid>` (nologin, locked, no groups); binds the uid to that hub user once |
| `ensure_project` | `project_id`, `gid`, `owner`, `slug`, `relabel` | records project → (gid, path); creates group `sxp-<id>` with no members; sets the dir to 2770 with ACLs. With `relabel`, labels the whole tree without following symlinks, and refuses while a session of the project runs |
| `submit` | `service_id`, `project_id`, `uid`, `mode`, `cpus`, `mem_gb`, `time_min`; optional `workload` (`jupyter` default, `terminal`, `batch`); `token` for jupyter/terminal; `code` for batch | runs `sbatch --uid=U --gid=P` with the fixed template (host Apptainer `--containall --no-home --cleanenv --net --network none`). jupyter/terminal: JupyterLab on a Unix socket; replies `job_id`, `socket_path`, `log_path`. batch: `python3 -I /job/main.py`; replies `job_id`, `log_path` |
| `cancel` | `service_id` | runs `scancel` on the job this helper recorded, after checking in squeue that its owner and name are unchanged |
| `job_status` | `service_id` | `sacct` for the job this helper recorded, answered only when sacct reports the recorded owner and name (else `job_identity_mismatch`); replies `job_id`, `state` (`pending`, `running`, `completed`, `failed`, `cancelled`, `timeout`, `out_of_memory`, `unknown`), `exit_code` (int, or null until it ends), `elapsed_s`, `cpu_s` |
| `kill_all` | none | cancels every live job this helper recorded (owner and name re-checked) |

**Batch jobs** run a short Python program. `code` is a string of 1 to 65536 UTF-8 bytes with no NUL; it
is data, never part of the job script. The helper writes it as root to `<session>/job/main.py`
(`root:<uid group>` 0640 in a 0750 dir, `O_EXCL|O_NOFOLLOW` through dir fds), and the template binds
`job/` read-only at `/job`. A batch job has no token and no socket dir. Batch jobs use their own caps
(`batch_max_*` in `[caps]`; per-job cpus, memory and time are also clamped to the global caps) and their
own pool, so an open JupyterLab does not block a batch job and vice versa. The audit log records the
program's sha256 and size, not its text.

**The project folder.** A member can write in a project and so could put a link in its place after the
helper checked it. `ensure_project` records which folder it checked (device and inode), `submit` opens the
path again without following links and refuses another folder (`project_folder_changed`), and the first
command inside the container compares the folder that was really bound. Another one ends the job with exit 90
before anything of the user runs.

**Groups a job holds.** Exactly two, and the job script exits 90 before Apptainer starts if it holds
anything else: the project group `--gid=P` (which grants the project directory) and the account's own
private group, which SLURM adds as the account's primary group and which cannot be dropped without
privileges. It is acceptable: `ensure_identity` creates that group with the account and gives it no
members, so it opens nothing but files the same uid already owns (its session home, `job/` read access,
its own log). No other account or project ever carries it.

`sweep` (from the systemd timer) removes scratch (`home/`, `run/`, `job/`) from ended sessions after 1 h
and the whole session, log included, after 7 days.

## Install (only after design review; each step is an ISMS change-log row)

```bash
cd sif && ./build.sh 1.0.0 /some/outdir        # prints the SIF sha256 -> config sif_sha256
sudo ./install.sh /path/to/config.toml /some/outdir/jupyter-1.0.0.sif
```

`install.sh` is idempotent. It installs the package root-owned under `/usr/local/libexec`, the config
under `/etc`, the SIF and sessions dir under the root-owned `/var/lib/scitex-jupyter`, and the
systemd units, then runs `check-config` and (re)starts the service. It creates no accounts, groups or
labels; the helper does that per request, with its own checks.

The SIF `%post` must never touch host paths: in an unprivileged build, `/tmp` is the host's `/tmp`
(incident 2026-12-04).

## Tests

`tests/deployment/host_setup/jupyter_helper/` runs without root. The host programs are scripts that edit a scratch etc dir, and ids are chosen so every `chown` targets the test's own uid or gid.
