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
  even when configured.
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
  (`WorkspaceUnavailable`: "<id> is no longer kept; choose another version",
  changed in `.scitex/agent/tools.yaml` until there is a switch UI), never a
  run on another image. The `id` is the version's name
  (`sandbox-20261222_101500`; a `.sif` without its suffix), derived only in
  `agent_environment.image_id`. The AI agent stays in the Hub; only the
  SciTeX tools run in the container.
- **Where it runs (operator rulings 2026-12-22: uid 3403 "no stopgaps, no
  odd fallbacks; can't is can't, failure is failure"; uid 3401 an
  organisation gets an account with the same mechanism as a user; uid 3411
  1a the organisation's plan pays; uid 3423 payment and management belong to
  the payer).** A project's tools, catalogue refresh and Writer full compile
  run ONLY in the SciTeX Workspace（作業環境）of the project's OWNER, on the
  project's image (`console_app/services/user_workspace.py`,
  `workspace_owner.py`):
  - **Owner.** A person's project: the person's Workspace (it mounts
    `data/users/<user>` at `/home/<user>`), also for a collaborator's call.
    An organisation's project: the organisation's own Workspace, run by its
    **service account**, a real `User` named after the organisation's slug
    and linked as `Organization.service_account`
    (`organizations_app/service_account.py`, created on first need; no
    usable password, no Gitea or Linux account). It mounts
    `data/organizations/<org>` at `/home/<org>`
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
     `SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS` (300). It always starts on
     the shared image, so a project pinned to another kept version cannot
     start one ("choose <current> in tools.yaml").
  3. On another image: "SciTeX Workspace runs <A>; this project needs <B>."
     with the fix (own Workspace: "Restart the Workspace on <B>." plus the
     Workspace page URL; a collaborator's owner can restart theirs; an
     organisation's restarts on its own once it stops when idle); a busy
     Workspace is never restarted. No image record (started before it was
     kept): "started before image recording; restart it", never a guess.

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
  so relative output paths should land in the project. **Not yet true with a
  root broker (dev, 2026-12-22):** its Workspace runs as the compute uid and
  takes `<compute home>/proj/<slug>` as the project
  (`terminal_broker/_alloc_identity.py`), a folder the Hub never reads.
  Run12 "saved" a figure there
  (`/var/lib/scitex-compute-homes/scitex-u<uid>/proj/<slug>/`). Mounting the
  Hub's own folder needs the compute uid to reach it (operator ruling uid
  3522: user data moves out of the operator's home, each folder owned for
  its compute account); until then the result checks below keep the model
  and the user from being told a file was saved. The material-grade checks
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
