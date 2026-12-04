# scitex-jupyter-helper

The only path that submits project JupyterLab jobs. It is a small root service on the SLURM host:

- The hub (in a container, uid 1000) connects over `/run/scitex-jupyter-helper/helper.sock`.
- The socket is `root:<hub_gid>` mode 0660, so only the hub's group can connect (connecting to a Unix socket needs write permission).
- The helper then serves only the configured `hub_uid`, which it checks with `SO_PEERCRED`.
- Every request is written to the audit log before the reply is sent.
- Every value that decides what a job may do lives in the root-owned `/etc/scitex-jupyter-helper/config.toml`: image and checksum, binds, uid and gid ranges, node, caps.
- Requests carry only ids.

Design and threat model: scitex-hub `GITIGNORED/design/jupyter-isolation-20261204.md`.

## Verbs (one JSON object per connection)

| verb | fields | effect |
|---|---|---|
| `health` | none | helper version; whether the SIF matches its pinned sha256 |
| `ensure_identity` | `uid`, `hub_username` | creates or verifies `scitex-u<uid>` (nologin, locked, no groups); binds the uid to that hub user once |
| `ensure_project` | `project_id`, `gid`, `owner`, `slug`, `relabel` | records project → (gid, path); creates group `sxp-<id>` with no members; sets the dir to 2770 with ACLs. With `relabel`, labels the whole tree without following symlinks, and refuses while a session of the project runs |
| `submit` | `service_id`, `project_id`, `uid`, `token`, `mode`, `cpus`, `mem_gb`, `time_min` | runs `sbatch --uid=U --gid=P` with the fixed template (host Apptainer `--containall --no-home --cleanenv --net --network none`, Jupyter on a Unix socket) |
| `cancel` | `service_id` | runs `scancel` on the job this helper recorded, after checking in squeue that its owner and name are unchanged |

`sweep` (from the systemd timer) removes scratch from ended sessions after 1 h and the whole session after 7 days.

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
