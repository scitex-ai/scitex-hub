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
- **Where it runs (operator ruling 2026-12-22, uid 3403: "no stopgaps, no odd
  fallbacks; can't is can't, failure is failure").** An own project's
  (`file_changes.in_user_home`) tools, catalogue refresh and Writer full
  compile run ONLY in the caller's SciTeX Workspace（作業環境）on the
  project's image (`console_app/services/user_workspace.py`):
  1. Running on the project's image (recorded at the allocation's start,
     `WorkloadSession.tags["scitex.image"]`): `srun --overlap` into it.
  2. Not running: started through the Workspace page's own start
     (`environment.request_start`: spend gate, then the broker's
     `env_start`), shown as "SciTeX Workspace（作業環境）を起動中…" /
     "Starting SciTeX Workspace…" (the pane step's `steps`; a compile log
     line), and waited for up to `SCITEX_HUB_WORKSPACE_START_TIMEOUT_SECONDS`
     (300). It always starts on the shared image, so a project pinned to
     another kept version cannot start one ("choose <current> in tools.yaml").
  3. On another image: "SciTeX Workspace runs <A>; this project needs <B>.
     Restart the Workspace on <B>." plus the Workspace page URL; a busy
     Workspace is never restarted. No image record (started before it was
     kept): "started before image recording; restart it", never a guess.

  Every failure (spend gate, broker, a failed start with its reason such as
  a full queue, a timeout, a mismatch) is one `WorkspaceUnavailable(reason,
  fix, url)`: the tool's result (`ok: false`, `error`, `reason`, `fix`,
  `url`) or the compile's error; nothing else runs. **Remaining stopgap:**
  organisation, collaborator and remote projects have no Workspace yet (a
  later step of `GITIGNORED/design-workspace-per-owner-no-fallback.md`); they
  run on the Hub server (`build_apptainer_exec_cmd`, `/workspace`) and every
  result (`ran_on`) and log says "ran on the Hub server (organisation and
  shared projects don't have a SciTeX Workspace yet)".
- **The image is shown.** Every container tool result carries
  `"image": "<id> (<source>)"`, read by the model and sent on the step's
  `tool_end` event, so the step's tag reads `figrecipe_plt_plot · done 1.5 s
  · image: sandbox-20261201_090000 (pinned)`. The system text says
  `SciTeX tools of this project run on Apptainer image <id> (<source>).` (or
  why they cannot run), and Writer's full-compile log starts with
  `Image: <id> (<source>)` and says where it ran (`Ran: ...`). Every result
  also carries `"ran_on"`.
- A call runs `python -I -c <client> call <tool> <json>` through
  `apptainer_runner.run_in_user_allocation` (given the Workspace's job, or
  `job_id=None` for the Hub server) for the selected project. The client
  changes into the project as the container sees it
  (`/home/<user>/proj/<slug>` in the user's Workspace, for their own project;
  `/workspace` on the Hub server), so relative output paths land in the
  project. **Not yet true with a root broker (dev, 2026-12-22):** its
  Workspace runs as the compute uid and takes `<compute home>/proj/<slug>`
  as the project (`terminal_broker/_alloc_identity.py`), a folder the Hub
  never reads. Run12 "saved" a figure there
  (`/var/lib/scitex-compute-homes/scitex-u<uid>/proj/<slug>/`), and paths in
  folders the Hub had made did not exist. Mounting the Hub's own folder
  needs the compute uid to reach it on the compute host first (today
  `data/users/<user>/proj` is not reachable by it); until then the result
  checks below keep the model and the user from being told a file was
  saved. The material-grade checks of 3b apply; a tool whose
  verb only reads needs view rights, any other edit rights.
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
