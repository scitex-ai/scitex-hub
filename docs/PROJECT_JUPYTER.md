# Project JupyterLab

Web JupyterLab for a hub project at `https://<host>/<owner>/<slug>/jupyter/`.

> **Status (2026-12-04): start is refused (fail closed).** The launcher
> described under "Architecture" below submitted `sbatch` from the hub. A
> non-root hub (prod runs as uid 1000, which owns every tenant's data) cannot
> pass `--uid`, so jobs ran as the hub's own uid. That launcher is **removed**.
> `start_jupyter` now refuses unless the isolated launcher exists: the user's
> own compute uid (`>= SCITEX_HUB_COMPUTE_UID_BASE`, never the hub's uid), host
> Apptainer `--containall --no-home --cleanenv`, submitted by a privileged host
> helper with a fixed job script. That helper is not installed in this
> release, so no JupyterLab can start, nothing is submitted, and no row is
> written. The proxy refuses any row without `config.isolation ==
> "apptainer-helper-v1"`. A leftover `SCITEX_HUB_JUPYTER_PYTHON` makes the
> settings refuse to load. Code: `jupyter_lab/_isolation.py`. The sections
> below describe the removed launcher and the proxy, which is unchanged; they
> will be rewritten when the isolated launcher and its own-origin gateway land.

This replaces the removed `?port=` localhost proxy (formerly documented here as
`CODE_WORKSPACE_PORT_PROXY.md`). That proxy let any signed-in tenant reach
another tenant's localhost Jupyter by choosing a port (CodeQL #9385) and ran
Jupyter under nested Apptainer inside the web container, which was removed on
2026-10-20 as a P2 security fix and must not come back.

## Architecture

```
browser ──HTTPS/WSS──> nginx ──> django (hub)
                                   │  login + owner/member check
                                   │  target = the project's own running row
                                   │  Authorization: token <service token>
                                   ▼
                     GATEWAY_HOST:<port>  (host.docker.internal → docker0)
                                   │
                    SLURM job on NODE: <PYTHON> -m jupyter lab --ip=BIND_IP
```

1. **Launch** (`POST /apps/console/api/services/<owner>/<slug>/start/`, type
   `jupyter`): the hub submits `sbatch --parsable --nodelist=<NODE>` with the
   batch script on **stdin** (never on disk, never in argv). A root hub submits
   with `--uid/--gid` of the starting user's compute identity. The job runs
   `<PYTHON> -m jupyter lab --ip=<BIND_IP> --port=<port> --ServerApp.base_url=/<owner>/<slug>/jupyter/
   --ServerApp.root_dir=<host project dir> --ServerApp.port_retries=0`. The token
   reaches Jupyter as `JUPYTER_TOKEN` (read by jupyter_server as
   `IdentityProvider.token`), exported inside the script, so it is not visible
   in `ps`. Option names were checked against jupyter_server 2.x as shipped with
   jupyterlab 4.6.
2. **Preflight** in the script: `<PYTHON> -c "import jupyterlab, jupyterlab_code_formatter"`
   and `<PYTHON> -m ruff --version` (or `ruff` next to the interpreter). A
   failure is written to the log and the job exits non-zero; the service ends as
   `error`.
3. **Log**: `sbatch --output=/dev/null`; the script appends all output to
   `~/.cache/scitex-hub/jupyter/<service_id>.log` in the starting user's home
   (slurmd cannot create missing directories for `--output`, so the script
   creates the directory itself, mode 700). The path is stored in the row's
   `config.log_path`.
4. **Port**: the first port in `[PORT_MIN, PORT_MAX]` not used by an active
   JupyterLab on the same node and not used by any row of the same project
   (`unique_together(project, port)`).
5. **Row**: `ProjectService` (no migration). `config` holds `slurm_job_id`,
   `node`, `bind_ip`, `gateway_host`, `port`, `token`, `base_url`, `log_path`
   and, once probed, `healthy` / `checked_at`. Status starts as `starting`.
6. **Accounting**: `begin_workload` before submit, `bind_job` with the real SLURM
   job id, `abandon_workload` (and the row deleted) if `sbatch` fails,
   `mark_stopped_by_job` on stop, idle stop and job end.

Code: `apps/workspace/console_app/services/jupyter_lab/` (`_settings`, `_launch`,
`_status`, `_access`, `_proxy_http`, `_proxy_ws`);
`ProjectServiceManager` delegates to it.

## Honest status

A service is `running` only if `squeue` reports the job `RUNNING` **and**
`GET http://<gateway>:<port><base_url>api/status` with `Authorization: token <t>`
answers 200 within `PROBE_TIMEOUT`.

| SLURM / probe | status |
|---|---|
| PENDING, CONFIGURING, …; or RUNNING but not answering | `starting` |
| RUNNING and probe 200 | `running` |
| gone (`Invalid job id`), FAILED, CANCELLED, TIMEOUT, COMPLETED, … | `stopped` if it was ever healthy, else `error`; workload closed |
| SLURM could not be asked | `starting` (nothing closed) |
| row without a SLURM job (pre-SLURM launcher) | `stopped` |

`refresh_status` runs on start (existing rows), on the service list API, and in
the proxy (which skips it for a `running` row checked within `STATUS_TTL`
seconds, so a page load does not run `squeue` per asset). Stop and idle
cleanup run `scancel <job>`.

TensorBoard, MLflow and Streamlit used nested Apptainer and are refused
("not available") until they have a SLURM launcher; the service-types API lists
only `jupyter`.

## Settings

Read from Django settings, then the environment, then the default.

| Setting | Default | Prod (proposed) | Notes |
|---|---|---|---|
| `SCITEX_HUB_JUPYTER_NODE` | none: start refused | `DXP480TPLUS-994` | `--nodelist`; dev: `scitex-compute-03` |
| `SCITEX_HUB_JUPYTER_BIND_IP` | none: start refused | `172.17.0.1` | `--ip=` on the node; unicast IP only (`0.0.0.0`, `::`, multicast refused) |
| `SCITEX_HUB_JUPYTER_PYTHON` | **removed**: any value makes the settings refuse to load | unset | belonged to the removed launcher (host venv, ran as the hub uid) |
| `SCITEX_HUB_JUPYTER_GATEWAY_HOST` | `host.docker.internal` | default | where django connects |
| `SCITEX_HUB_JUPYTER_PORT_MIN` / `_PORT_MAX` | `18800` / `18899` | default | port range on the node |
| `SCITEX_HUB_JUPYTER_PARTITION` | empty (cluster default) | `express` | |
| `SCITEX_HUB_JUPYTER_CPUS` | `1` | `2` | |
| `SCITEX_HUB_JUPYTER_MEM_GB` | `2` | `4` | |
| `SCITEX_HUB_JUPYTER_TIME` | `60` | `59` | minutes (`--time`) |
| `SCITEX_HUB_JUPYTER_MAX_PER_PROJECT` | `1` | `1` | active services (any type) per project; a second start returns the active JupyterLab |
| `SCITEX_HUB_JUPYTER_MAX_TOTAL` | `2` | `2` | active JupyterLabs across all projects; over it: "capacity reached", nothing submitted |
| `SCITEX_HUB_JUPYTER_OWNER_ONLY` | on | on | only the project OWNER may start or open JupyterLab; members get the same 404/4404 as strangers. A JupyterLab is code execution as the owner's compute uid on the node, so members stay out until job-uid sandboxing (egress to the host's internal services, filesystem reach) is reviewed. Only an explicit `0`/`false`/`no`/`off` admits members. |
| `SCITEX_HUB_JUPYTER_MAX_BODY_BYTES` | 64 MiB | default | HTTP request/response cap (fail closed) |
| `SCITEX_HUB_JUPYTER_WS_MAX_MESSAGE_BYTES` | 64 MiB | default | WebSocket message cap (close 1009) |
| `SCITEX_HUB_JUPYTER_PROXY_TIMEOUT` | `60` | default | seconds |
| `SCITEX_HUB_JUPYTER_PROBE_TIMEOUT` | `2` | default | seconds |
| `SCITEX_HUB_JUPYTER_STATUS_TTL` | `10` | default | seconds a `running` check is reused by the proxy |

Resource defaults are deliberately conservative; production sets its own.
Paths for the project directory follow the terminal: a root hub uses
`SCITEX_HUB_COMPUTE_HOME_ROOT/<owner>/proj/<slug>`, otherwise
`SCITEX_HUB_SLURM_USER_DATA_ROOT/<owner>/proj/<slug>`.

## Security model

- **Network exposure.** Jupyter listens on `BIND_IP` only, never on all
  interfaces. On prod the SLURM node is the internet-facing NAS; `0.0.0.0`
  would put Jupyter on every interface behind nothing but its token. The
  intended `BIND_IP` is the Docker bridge address (`docker0`, typically
  `172.17.0.1`) that `host.docker.internal` resolves to from the django
  container, so only the host and its containers can reach it. This requires
  NODE to be the Docker host (true on prod and dev).
- **Who.** Signed-in owner or member (`ProjectMembership`) of the project in the
  URL. Public visibility and staff grant nothing. Anonymous: login redirect
  (HTTP safe methods), 403 (unsafe), close 4401 (WS). Others: 404 / close 4404,
  identical to a missing project.
- **Where.** The target is the project's own active `jupyter` row, looked up by
  `(project, service_type)`. Before any socket opens, its `gateway_host` must
  equal `GATEWAY_HOST`, its port must lie in `[PORT_MIN, PORT_MAX]` and match
  the row, and its `base_url` must be `/<owner>/<slug>/jupyter/` for that
  project and equal the request's prefix. `?port=`, `?host=` and headers never
  take part; the query string is forwarded only as Jupyter's own API
  parameters. The path tail is refused if it has a scheme, backslash, control
  character or `.`/`..` segment.
- **Credentials.** The browser's `Cookie` and `Authorization` are stripped. The
  hub injects `Authorization: token <service token>` (`secrets.token_urlsafe(32)`
  per service, never empty). Only Jupyter's `_xsrf` cookie is forwarded, and only
  `_xsrf` comes back, re-scoped to `base_url` (`SameSite=Strict`). `sessionid`
  and `csrftoken` never reach Jupyter.
- **CSRF.** Jupyter's frontend sends `X-XSRFToken`, not the hub's `csrftoken`,
  so the view is `csrf_exempt` and instead requires, for POST/PUT/PATCH/DELETE,
  an `Origin` (or else `Referer`) that is http(s) with exactly this request's
  host (already validated against `ALLOWED_HOSTS`); otherwise 403. Jupyter's
  own allow_origin stays at its default; token-authenticated requests skip its
  origin check, and the hub enforces origin itself.
- **WebSocket.** `AllowedHostsOriginValidator` (asgi.py) plus, in the consumer,
  Origin present, host in `ALLOWED_HOSTS` and equal to the `Host` header,
  otherwise close 4403 before accept. Frames are relayed both ways; messages
  over `WS_MAX_MESSAGE_BYTES` close with 1009. The upstream client never uses
  an environment proxy.
- **Responses.** Capped at `MAX_BODY_BYTES` (502 over the cap, never truncated);
  only an allowlist of response headers passes; `Location` only when it stays
  under `base_url`. Responses are returned as streaming responses so the hub's
  HTML-injecting middlewares leave JupyterLab pages untouched.
- **Run as.** The job runs as the starting user's compute uid (root hub). A
  JupyterLab terminal is a shell as that uid on NODE; members who reach the
  owner's running JupyterLab act as the owner's uid. Treat membership
  accordingly.

## nginx

`nginx_prod.conf` and the dev `nginx.conf` have a dedicated
`location ~ ^/(?!api/|ws/)[^/]+/[^/]+/jupyter/` (so `/api/` and `/ws/` keep their own locations) with WebSocket upgrade headers,
`proxy_buffering off` and 3600 s read/send timeouts. The rest of the site keeps
its 120 s timeouts.

## Prod notes

- The NAS `slurm.conf` declares `CPUs=12` while the hardware has 4 threads. Fix
  the host SLURM configuration separately before relying on CPU caps there.
- The Docker host firewall must allow the django container to reach
  `BIND_IP:PORT_MIN-PORT_MAX` on the bridge.

## How to verify

1. Tests (no SLURM or Jupyter needed: fake SLURM on PATH, loopback servers):
   `pytest tests/apps/console_app/services/jupyter_lab/`.
2. On a configured host, start from the console (or
   `POST /apps/console/api/services/<owner>/<slug>/start/` with
   `{"service_type": "jupyter"}`); the answer is `starting` with
   `url: /<owner>/<slug>/jupyter/`.
3. `squeue --me` on NODE shows `scitex-jupyter-<id>`; `ss -ltn` on NODE shows
   the port bound to `BIND_IP` only.
4. List services until `running`, then open `/<owner>/<slug>/jupyter/`.
   Check as a stranger (404), signed out (login), with `?port=` (same server).
5. Stop: the job disappears from `squeue`, the service is `stopped`.
6. Failure: the log at `config.log_path` explains a preflight failure.
