# Assistant pane: SciTeX tools in the project's container

Section 3d of [assistant-actions.md](assistant-actions.md) (moved here for
size); its "3b" and "3c" are that file's sections. The SciTeX-way gates
around these tools are in [assistant-gates.md](assistant-gates.md).

Operator, 2026-12-21/22: the pane uses every SciTeX package's tools by running
them inside the user's Apptainer container, so "make a figure" means FigRecipe
writes it into the project and every computation keeps its history there.
`assistant/container_operations.py` offers the tools of `scitex mcp start` as
it runs in the container:

```bash
SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=true   # kill switch; default true
# Tool-name prefixes offered (empty = plt, figrecipe, writer, clew, dataset,
# scholar, io, stats, session, template, introspect, notebook).
SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=plt,figrecipe,stats
SCITEX_HUB_ASSISTANT_CONTAINER_TIMEOUT_SECONDS=180
# Tool-name verbs that wait for the user's Confirm (empty = delete, remove,
# clean, purge, reset, run, exec, execute, submit, kill, cancel, push,
# publish, send, upload).
SCITEX_HUB_ASSISTANT_CONTAINER_CONFIRM_VERBS=
# The same per-app map as 3c, matched on TOOL NAMES here (the figure tools
# need no entry: every page offers them).
SCITEX_HUB_ASSISTANT_APP_TOOLS='{"seri": ["stats_*"], "*": []}'
```

- A tool's group is its name's prefix before the first `_`
  (`figrecipe_plt_plot` is `figrecipe`). `hub`, `cloud` and the fleet and ops
  groups (`agent`, `cards`, `hpc`, `container`, `tunnel`, `notification`,
  `dev`, `browser`, `usage`, `skills`, `linter`, `app`) are never offered,
  even when configured. Nor are any group's `<group>_skills_list` /
  `<group>_skills_get` (`container_catalogue.is_offered`, by suffix): they
  duplicate the pane's in-process `skill_read` (3e of assistant-actions.md),
  cost tool slots, and each call would start the Workspace.
- A group the user switched off on the MCP Tools page is off here too: the
  switch is the group in upper case (`STATS` is `stats_*`), and `PLT` also
  covers `figrecipe_*`.
- Every page the pane opens on offers the figure tools (`figrecipe_*`,
  `plt_*`; operator 2026-12-22, uids 3406/3408: figures are cross-app). Other
  tools need patterns for the page's app in `APP_TOOLS`.
- The model is told what it has for figures
  (`container_operations.figure_tools_note`): the figure tools by name, or the
  fact that leaves it without them: switched off on this server (the kill
  switch, or no figure group configured), switched off by the user (`PLT`),
  still being listed for the project's image, or absent from that image.
- The tool list is `list` run in a container, cached per image version: the
  selected project's image (below), else the shared one
  (`agent_environment.current_image`). While it is empty the pane offers no
  container tool and lists them in the project's image in a background
  thread; or fill it with `python manage.py refresh_container_tools
  --image-version <id>` (uses the Hub's own scitex).
- **Which image (operator, 2026-12-22).** Every official image version is
  kept, never overwritten, and a project runs on the version that was latest
  when it was created (recorded in `.scitex/agent/tools.yaml`, `container:`).
  `agent_environment.project_image(root, username=...)` returns
  `{id, path, scitex, pinned, source}`, in this order:
  1. `user`: the user's own container (`UserProfile.apptainer_container_path`);
  2. `pinned`: the recorded version, found as `<version>/` or
     `<version>.sif` under `SCITEX_HUB_IMAGE_VERSIONS_DIR` (empty: the folder
     `SINGULARITY_IMAGE_PATH` resolves into, so `current-sandbox`'s siblings);
  3. `current`: no record; the shared image.

  A recorded version that is not on disk is a failure
  (`WorkspaceUnavailable`: "<id> is no longer kept; choose another version"),
  never a run on another image. The `id` is the version's name
  (`sandbox-20261222_101500`; a `.sif` without its suffix), derived only in
  `agent_environment.image_id`. The AI agent stays in the Hub; only the
  SciTeX tools run in the container.
- **On the compute node.** The Hub and the nodes may have the images at
  different paths, so the map is explicit (`console_app/services/workspace_image.py`):

  | What | The Hub's view | The compute nodes' view |
  |---|---|---|
  | the shared image (a link) | `SCITEX_HUB_SINGULARITY_IMAGE_PATH` (default `/app/singularity/current-sandbox`) | `SCITEX_HUB_SLURM_CONTAINER_PATH` |
  | the folder of kept versions | `SCITEX_HUB_IMAGE_VERSIONS_DIR` (empty: where the link leads) | `SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR` |
  | a user's own container | in the user's data folder | in the user's data folder there |

  Unset `SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR` (and different paths): only the
  shared image can start, by its link; another version fails, saying so:
  **a project pinned to another version then cannot start a terminal or run a
  tool** (production settings:
  [self-host.md](../deployment/self-host.md#workspace-image-versions)). The
  dev compose mounts `${SCITEX_HUB_HOST_IMAGES_DIR:-../../../deployment/singularity}`
  at `/app/singularity`. The broker admits a path only when it is the shared
  image, a kept version or the user's own container (`workspace_image.admit`),
  and uses its own values, never the message's.
- **Switching.** The project's Settings, Environment, or the operation
  `hub.projects.update` with `image_version` (`hub.image-versions.list` gives
  the IDs). The choice is an ID of a kept version, never a path. A project with
  an empty version runs on the shared image; nothing writes one into it.
- **Where it runs (operator rulings 2026-12-22: uid 3403 "no stopgaps, no
  odd fallbacks; can't is can't, failure is failure"; uid 3401 an
  organisation gets an account with the same mechanism as a user; uid 3411
  1a the organisation's plan pays; uid 3423 payment and management belong to
  the payer).** A project's tools, catalogue refresh and Writer full compile
  run ONLY in the SciTeX Workspace（作業環境）of the project's OWNER, on the
  project's image (`console_app/services/user_workspace.py`,
  `workspace_owner.py`):
  - **Owner.** A person's project: the person's Workspace (it mounts
    `<users root>/<user>/proj` at `/home/<user>/proj`; "Where user data
    lives" below), also for a collaborator's call.
    An organisation's project: the organisation's own Workspace, run by its
    **service account**, a real `User` named after the organisation's slug
    and linked as `Organization.service_account`
    (`organizations_app/service_account.py`, created on first need; no
    usable password, no Gitea or Linux account). It mounts
    `<orgs root>/<org>/proj` at `/home/<org>/proj`
    (`environment.workspace_homes`) through the same start, image record,
    idle rule and paths as a person's. Either way the project is at
    `/home/<owner>/proj/<slug>`.
  - **Before anything runs or starts:** the caller passes the Hub's project
    permission check (`filesystem.permissions.is_project_member`: the owner
    or a collaborator whose access has not expired; anyone else, another
    organisation member not on the project included, is refused), and the
    folder must be `<owner's home>/proj/<slug>`. A remote (SSHFS) project's
    mount is on the Hub only: "Remote projects can't run tools yet", no local
    exec.
  - **Billing.** A start is new compute billed to the Workspace's account:
    the spend gate of `environment.request_start` is keyed to the owner (the
    organisation's service account, or the project's owner), and the
    allocation's `WorkloadSession` row is the owner's
    (`workload_sessions.resolve_terminal_owner`). The caller is never
    charged. A refusal names the payer and who can fix it: "<org>'s plan
    cannot pay for this run: ...", "An administrator of <org> (<admins>) can
    add credit or raise its spend cap; the run is never charged to you." with
    the organisation's page, or "<owner>, the project's owner, can add
    credit ...". (The organisation has no billing page of its own yet.)
  1. Running on the project's image (recorded at the allocation's start,
     `WorkloadSession.tags["scitex.image"]`): `srun --overlap` into it.
  2. Not running: started through the Workspace page's own start
     (`environment.request_start`: spend gate, then the broker's
     `env_start`), shown as "SciTeX Workspace（作業環境）を起動中…" /
     "Starting SciTeX Workspace…", or for another owner "<org> の SciTeX
     Workspace（作業環境）を起動中…" / "Starting <org>'s SciTeX Workspace…"
     (the pane step's `steps`; a compile log line), and waited for up to
     `SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS` (300). It starts on the
     project's image, whoever starts it (a run, the Workspace page, a
     terminal's Start, an SSH login).
  3. On another image, or without an image record (started before it was
     kept, or recorded on the link itself while the Hub could not see the
     images; never a guess): an account has one Workspace, so
     - **unused**: it is stopped and started on the needed image (the spend
       gate first), shown as "Restarting SciTeX Workspace on <B> (it ran
       <A>)…";
     - **in use**: never stopped; "SciTeX Workspace runs <A>; this project
       needs <B>. It is in use (<why>), so it was not restarted." and what to
       do. In use (`terminal_broker/_environment._in_use`) means a terminal
       has a page or SSH login connected, or had input or output within 5
       minutes; it was started, attached to, detached from or ran a tool
       within the last minute; the user has a compute job queued or running;
       it is still starting; or any program but a shell at its prompt runs in
       it, a background one too (`_running_programs.py` lists the instance's
       processes in a job step; if it cannot, nothing is stopped). A shell
       left at its prompt with no page connected does not keep it.

     A terminal attaches to a running Workspace whatever its image, and says
     so in one line naming both images and how to change it.

  Every failure (permission, remote, the organisation's account, spend gate,
  broker, a failed start with its reason such as a full queue, a timeout, a
  mismatch) is one `WorkspaceUnavailable(reason, fix, url)`: the tool's
  result (`ok: false`, `error`, `reason`, `fix`, `url`) or the compile's
  error; nothing else runs. `ran_on` and the log say where and for whom:
  "ran in your SciTeX Workspace (job <id>)", "ran in <org>'s SciTeX
  Workspace for <member> (job <id>)".
  `apptainer_runner.build_apptainer_exec_cmd` (a local `apptainer exec`) is
  no run path for any of these; it stays only in the dev-app runner
  (`apps_app/services/dev_app_runner.py`), whose local sandbox of a
  developer app's context builder is the product.
- **The image is shown.** Every container tool result carries
  `"image": "<id> (<source>)"`, read by the model and sent on the step's
  `tool_end` event, so the step's tag reads `figrecipe_plt_plot · done 1.5 s
  · image: sandbox-20261201_090000 (pinned)`. The system text says
  `SciTeX tools of this project run on Apptainer image <id> (<source>).` (or
  why they cannot run), and Writer's full-compile log starts with
  `Image: <id> (<source>)` and says where it ran (`Ran: ...`). Every result
  also carries `"ran_on"`.
- A call runs `python -I -c <client> call <tool> <json>` through
  `apptainer_runner.run_in_user_allocation` (given the owner's Workspace's
  job; without one it refuses) for the selected project. The client changes
  into the project as the container sees it (`/home/<owner>/proj/<slug>`),
  so relative output paths land in the project: with a root broker the
  Workspace runs as the owner's compute uid and binds the Hub's own folder,
  `<owner's data folder>/proj`, at `/home/<owner>/proj`
  (`terminal_broker/_alloc_identity.py`), which that uid may write ("Where
  user data lives" below). Before that (Run12, dev 2026-12-22) a figure was
  "saved" in `<compute home>/proj/<slug>`, a folder the Hub never reads;
  the result checks below still keep the model and the user from being
  told a file was saved when it was not. The material-grade checks
  of 3b apply; a tool whose
  verb only reads needs view rights, any other edit rights.
- **Path arguments stay in the project.** Before a container tool runs,
  every argument under a key ending in `path`, `paths`, `dir` or `dirs`
  (nested ones too) must be a project-relative path (`figures/x.png`; the
  tool creates a missing folder) or an absolute one inside the project as
  the container sees it. A path with `..`, starting at `~`, or absolute
  elsewhere is refused unrun, and the error names the argument for the
  model (`tool_paths.py`, also how `step_files.py` reads a reported path).
- **What a step left is stated, not claimed.** A writing container tool's
  result gets `project_files` (the files the step created or changed in the
  project, from the tree compare) and, for a reported `*path` that is no
  file in the project, `not_in_project` and a `warning` the model reads
  (`step_files.py`). A figure tool satisfies the finish gate's figure check
  only with a figure file in those changes (`finish_gate.py`).
- **A step keeps its result or error.** `AssistantStep.result_text` and the
  `tool_end` event's `detail` hold the result as the model read it, secrets
  masked, cut to 2 KB; a read's contents are not kept (`step_records.py`).
  The tag opens to it, and the saved message keeps each tag's outcome and
  detail so it opens after a reload too; a shared conversation shows names
  only.

## Where user data lives, and who may write it

Operator ruling 2026-12-22 (uid 3522, option 1a): user data lives in a place of
its own, not in anyone's home, and each owner's folder is read-write for that
owner's compute account only. Measured on dev before (compute-03): the data was
`/home/ywatanabe/proj/scitex-hub/data/users` (`/home/ywatanabe` is `0750`, so
no compute uid could even traverse to it), `data/users/<user>/proj` was
`root:root 0755`, and a tool running as `scitex-u<uid>` could not write in the
project (Run12: a figure "saved" in the project was nowhere the Hub could see).

**One source of truth for the place** (`config/data_roots.py`). This process's
view: `users_data_root()` = `settings.USER_DATA_ROOT`
(`SCITEX_HUB_USER_DATA_ROOT`) or `<BASE_DIR>/data/users`; `orgs_data_root()` =
`settings.ORG_DATA_ROOT` (`SCITEX_HUB_ORG_DATA_ROOT`) or `organizations`
beside it. The compute nodes' view: `SCITEX_HUB_SLURM_USER_DATA_ROOT` and
`SCITEX_HUB_SLURM_ORG_DATA_ROOT` (default: `organizations` beside it). Every
reader (`filesystem.paths`, `permissions.get_user_data_root`, uploads,
`unix_user`, the broker's `_paths`, the terminal config, health check, app
finders, ...) goes through these; nothing names a person's home. The
broker's start scripts go to `.cache/alloc-scripts` beside the users root.
`user_data_access.OwnerHomes` pairs both views for one owner (`person(user)`,
`organisation(slug)`; `owner_homes(username)` asks the database which).

**Who may write it** (`console_app/services/user_data_access.py`; no ACLs:
`setfacl` is not installed on the dev host):

| What | Owner : group | Mode | Why |
|---|---|---|---|
| users / organizations root | unchanged (root) | `0711` | every compute uid traverses to its own folder; nobody lists who else has one |
| an owner's folder and every folder in it | unchanged : `scitex-u<uid>` | `2770` | setgid: everything created later gets the compute group; others nothing |
| a file the compute uid owns | unchanged : `scitex-u<uid>` | unchanged | its own choice stands (an ssh key stays `0600`) |
| any other file (the Hub's, root-owned) | unchanged : `scitex-u<uid>` | group = owner's bits, others none | the compute uid reads and writes what the Hub wrote |

The compute account's only group is its own (gid == uid, no supplementary
group), so the group admits exactly that uid; the Hub is root and needs no
bits. Ownership never changes hands: the Hub keeps owning what it wrote, the
job what it wrote. A root Hub process runs with umask `002`
(`apply_hub_umask`, from `ConsoleAppConfig.ready`), so what it writes into a
setgid folder (uploads, `hub_files_create`, app operations, git) is
group-writable at once; files that must stay private set their mode
themselves (`ssh_service` keys `0600`). A root Hub's
`ensure_workspace_sync` pins the skeleton to `2770` (never the `0755` floor a
non-root Hub uses). A non-root Hub (the prod image runs as uid 1000) cannot
give folders to other groups and keeps its own model
(`unix_user.ensure_user_data_dir`, the host helper's project groups).

**Where it is applied.** `manage.py migrate_user_data --apply` walks every
owner's folder once (`relabel`). After that, setgid and the Hub's umask `002`
keep every new entry right, so a Workspace start or attach never walks the
tree: a root broker, when it adopts the compute identity
(`terminal_broker/_alloc_identity.adopt_compute_identity` ->
`secure_data_folder` -> `check_owner_home`), checks and repairs only the root
(`0711`), the owner's folder and its `proj/` (`2770`, compute group): O(1),
whatever the folder holds (dev: 14 GB across 187 users; first start is
already 34-47 s). A folder whose top does not have the compute group was never
migrated: a new owner's (the Hub's skeleton, at most `START_WALK_LIMIT` =
1000 entries, counted on a dry run that stops there) is relabelled whole; a
bigger one refuses the start with a sentence naming `manage.py
migrate_user_data`. A folder that cannot be secured stops the start too.
The walk is fd-based with `O_NOFOLLOW` and re-checks each entry against its
`lstat`, like the host helper's `projects.relabel`: symlinks are never
followed, and devices, FIFOs, sockets, files with more than one hard link,
anything owned by another uid, and other filesystems mounted inside (an SSHFS
project) are left alone and reported. The instance binds only the owner's own
folder: `foreign_user_data_binds` refuses any bind under either data root that
is not inside it, and any compute home but the uid's.

**Moving the data** (`manage.py migrate_user_data`; engine
`services/user_data_migration.py`). Dry run by default: it prints every copy,
root mode, and per-owner relabel (counts and examples), and warns about a
folder above the data that others cannot traverse.

```bash
# in place: roots 0711, every owner with a compute identity relabelled
python manage.py migrate_user_data [--apply]
# copy the whole data folder (users/, organizations/, ssh_keys/, .cache/, ...)
python manage.py migrate_user_data --to /srv/scitex-hub/data           # plan
python manage.py migrate_user_data --to /srv/scitex-hub/data --apply   # root only
```

`--to` is a path as the command's process sees it (in the dev container, mount
the new host folder first, e.g. `docker compose run --rm -v
/srv/scitex-hub/data:/new django python manage.py migrate_user_data --to /new`).
The target is set to `0711` even when it exists (docker makes a bind mount
point `0755`). The source is never changed: each entry is copied through `.<name>.partial`
and renamed when complete, so a re-run continues; symlinks are copied as
links; nothing crosses into another filesystem. An owner without a compute
identity is closed to others (`2770`); its first Workspace start gives it the
group if it is small (see above), otherwise refuses until `migrate_user_data
--apply` is run again (the owner has a compute identity by then; a re-run only
touches what differs). Then point the Hub at the copy: dev compose mounts
`${SCITEX_HUB_HOST_DATA_DIR:-../../../data}` at `/app/data` (django, celery
worker and beat), so set `SCITEX_HUB_HOST_DATA_DIR=/srv/scitex-hub/data` and
`SCITEX_HUB_SLURM_USER_DATA_ROOT=/srv/scitex-hub/data/users` (organisations
follow beside it), restart, check a Workspace start writes into the project,
and only then remove the old folder. Every folder above the new place needs
`o+x` (`/srv` is `0755`).
