# Assistant pane: AI destinations and app actions

The assistant pane (the agent panel beside every page, `/chat/?embed=1`) is
where users ask the AI to do things. Two rules (operator, 2026-12-16):

1. The user can switch the AI model at any time. The list comes from
   configuration, never from code.
2. The AI does app actions itself ("compile the PDF in Writer and open it in
   Live Paper"). Every action is an endpoint the app already serves, delivered
   to the AI as a tool. UI copy points people to ask the AI rather than listing
   manual steps.

## 1. AI destinations (configuration)

On a managed deployment (`SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=true`):

| Setting | Meaning |
|---|---|
| `SCITEX_APP_LLM_PROVIDER` / `_MODEL` / `_API_BASE` / `_API_KEY` | The default destination (first in the list), as before. |
| `SCITEX_HUB_ASSISTANT_DEFAULT_LABEL` | Its name in the pane; empty = `provider · model`. |
| `SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS` | `true` when that endpoint accepts OpenAI-style tool calls. |
| `SCITEX_HUB_ASSISTANT_DESTINATIONS` | More destinations, a JSON list (below). |
| `SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE` | The highest material grade the default destination may receive (default `internal`; section 3b). |

```json
[
  {"label": "Qwen · TSUBAME", "provider": "TSUBAME", "model": "qwen3",
   "api_base": "https://inference.example/v1",
   "api_key_env": "SCITEX_HUB_TSUBAME_API_KEY", "tools": true},
  {"label": "Groq", "provider": "Groq", "model": "openai/gpt-oss-20b",
   "api_base": "https://api.groq.com/openai/v1",
   "api_key_env": "SCITEX_HUB_GROQ_API_KEY", "tools": true}
]
```

* Keys are never written in the list: `api_key_env` names the variable that
  holds the key, and only `SCITEX_*API_KEY` names are read.
  Or `api_key_file` names a file inside `SCITEX_HUB_ASSISTANT_KEY_DIR`
  (default `/run/secrets`; a key mounted read-only), read per request.
* `"clearance"` is the highest material grade the entry may receive
  (`public`, `internal` default, `confidential`; section 3b).
* `"staff_only": true` lists an entry only for staff and the usernames in its
  `"users"` list (test accounts); others neither see it nor can name it (409).
  For endpoints whose terms forbid third-party use (TSUBAME).
* An entry that does not validate (scheme, host, credentials in the URL, a
  key variable outside `SCITEX_*API_KEY`) is left out and logged.
* `GET /apps/llm/api/model/` returns `destinations` (id, label, provider,
  model, api_base, tools, clearance). The browser sends the chosen `destination_id`; the
  server refuses an id it does not list (409). Nothing else changes for
  metering: requests are made exactly as before, per destination.
* **No automatic switching** (operator, 2026-12-22: "Making it a fallback is
  not OK; switching by hand is fine"). A turn goes to the destination the
  user chose, or to none; the user switches models by hand in the pane.
  Before a turn the chosen endpoint is probed (`GET {api_base}/models`,
  cached `SCITEX_HUB_ASSISTANT_HEALTH_CACHE_SECONDS`, default 30). Down
  (connect error, timeout, 5xx other than 501, 401/403, empty key file):
  the turn ends with one error line, "<label> is unavailable right now. You
  can pick another model in the pane's model switcher." No model is called.
  The old `"fallback"` key is ignored and logged once at WARNING.
* `"wait_through_gap_seconds"` (old name `"fallback_after_seconds"`, still
  read) waits out a short gap of the SAME destination (TSUBAME's serving
  windows switch with a few seconds' gap): one "Switching over. Please wait
  a moment…" line, probes with backoff
  (`SCITEX_HUB_ASSISTANT_RETRY_INITIAL_SECONDS` / `_MAX_SECONDS`), then the
  turn is served by it, or, once the outage is older than that many
  seconds, refused as above.
* The pane's system text starts with who the assistant is, from the
  destination actually used, so an open-weights model does not introduce
  itself as another company's product.

## 2. App actions (tools)

An action is a Python object an app contributes; the assistant offers it to
the model as a tool when the chosen destination has `tools: true`.

```python
# apps/workspace/<app>/assistant_actions.py
from apps.infra.llm_app.assistant.actions import (
    ActionContext, ActionResult, AssistantAction, call_view,
)

def compile_pdf(ctx: ActionContext, arguments: dict) -> ActionResult:
    from .views import compile_full_view           # the app's own endpoint
    status, data = call_view(ctx, compile_full_view, method="POST",
                             body={"doc_type": "manuscript"},
                             project_id=ctx.project.id)
    return ActionResult({"ok": status == 200, **data})

ACTIONS = [
    AssistantAction(
        name="writer_compile_pdf",            # [a-z][a-z0-9_]*, unique
        app="Writer",
        title="Compile the manuscript to PDF",  # shown in the pane
        description="Builds the PDF ...",       # for the model
        parameters={"type": "object", "properties": {}, "required": []},
        run=compile_pdf,
        needs_project=True,                   # offered only with a project
    ),
]
```

Then list the module in `SCITEX_HUB_ASSISTANT_ACTION_MODULES` (comma-separated;
the default lists Writer and Live Paper).

Rules:

* **Wrap the app's endpoint; do not reimplement it.** `call_view` runs the
  view as the user who asked, so permissions, quotas, sandboxing and billing
  are the endpoint's own.
* **Projects the user can reach.** `ctx.project` is resolved from the pane's
  project with the Hub's one rule (`project_scope.find_accessible_project`):
  owned or shared, named as `owner/slug`, `owner~slug`, `prj_<hex>` or a bare
  slug. An action that needs a project is not offered without one, and one
  marked `needs_edit` is not offered to a view-only collaborator.
* **Never silent.** Every action a gate leaves out (no project, a project the
  user cannot reach, view-only access, a model that runs no tools, an app not
  enabled for the pane) is named with its reason to the model (one system
  line) and to the user (an `unavailable` stream event, shown once per change
  as a neutral line): `assistant/availability.py`.
* **Opening a page.** Return `ActionResult(data, open_url="/apps/...",
  open_label="Live Paper")`. The pane shows a link and navigates the page
  beside it there (same-site `/apps/` paths only); the panel stays open.
* **Results are short JSON** (capped at 4000 characters) the model reports in
  a sentence. Failures return `{"ok": false, "error": "..."}` with text safe
  to show; exceptions are logged and become "The action failed."
* **Tests** use a real action module and a local OpenAI-compatible server
  (see `tests/apps/llm_app/test_assistant_pane_switch_and_actions.py`).

Built in today:

| Tool | App | What it does |
|---|---|---|
| `writer_compile_pdf` | Writer | Runs Writer's full compile for the selected project and waits for the PDF. |
| `live_paper_open` | Live Paper | Opens the project's compiled paper in Live Paper (says to compile first when there is no PDF). |

## 3. An app's `scitex.apis` operations (no Hub code per app)

On an app page (`/apps/<package>/?project=owner/slug`) the pane also offers
that app's **project-scoped operations** - the ones it declares through
scitex-sdk's `scitex.apis` entry point and the Hub already serves as REST
(`/api/v1/<package>/`) and hosted MCP. Code:
`apps/infra/llm_app/assistant/app_operations.py`.

| Setting | Meaning |
|---|---|
| `SCITEX_HUB_CHAT_PROJECT_API_PACKAGES` | Packages whose operations the pane offers (e.g. `seri`). Default: none. |
| `SCITEX_HUB_API_ENABLED_OPERATIONS` | Operation ids served at all (the REST/MCP allowlist; default deny). |
| `SCITEX_HUB_ASSISTANT_CONFIRM_VERBS` | Verbs that run only after the user confirms; empty = delete, remove, purge, clean, archive, revoke, reset, restore, rollback, uninstall. |
| `SCITEX_HUB_ASSISTANT_MAX_STEPS` | Actions one turn may run (default 8). |
| `SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS` | Wait for one action (default 120). |
| `SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS` | Longest wait an action may declare (default 600). |
| `SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS` | Whole turn (default 600). |

* **Long operations.** An operation declares how long it may take through
  its scitex-sdk `ApiOperation(compute_cost=...)`: `light` (the default)
  waits the step limit, `standard` 300 s, `heavy` the Hub's longest
  (`SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS`). A Hub action sets
  `AssistantAction(timeout_seconds=...)`. A step still working when the
  wait ends is `running`, never `failed`: the pane shows 「まだ処理中です（N
  秒経過）。終わったら結果を表示します」, the model is told not to run it
  again, and the logged `AssistantStep` gets the real outcome when the
  worker finishes.

* **Tools.** The SDK's MCP tool name, description and input schema
  (`seri_survey_runs_run`, ...). `project` is not in the schema: the Hub
  fills in the pane's selected project (owned or shared), whatever the model
  sends.
* **Authority.** Each call runs the operation's own REST view with the chat
  request's session: the Hub's caller hook, project authorization, CSRF,
  scopes, rate limits, idempotency (a key derived from the chat request's) and
  metering are exactly the REST endpoint's.
* **Steps in the pane.** `tool_end` carries `status` (ok, failed, running,
  refused, needs_confirmation), `note` for a running step, `duration_ms` and `url` when the result's
  `data.url` is a same-site `/apps/` page; the pane marks the step and links
  the result.
* **Confirmation.** A confirm verb is not run: the stream sends `confirm`
  with a token, the pane shows a Confirm button, and the next message carries
  `confirm_token`. The server runs exactly the stored call, once, for the same
  user and project, within 10 minutes.
* **Log.** Every model round (with the provider's token usage) and every
  action is a `llm_app.AssistantStep` row (`turn_id` groups one message), for
  time and cost measurement.
* **Limits.** Past the step or turn limit the model is asked, without tools,
  to say what was done and what is left. A timed-out action's worker thread
  is not killed; the pane stops waiting for it.
* **Provider limits.** A provider's per-minute limit (429; Groq on-demand:
  8,000 TPM per model, and the reply budget `max_tokens` counts) is waited
  out for up to 90 s per round (`SCITEX_HUB_ASSISTANT_RATE_LIMIT_WAIT_SECONDS`):
  the provider's retry-after when given, else backoff 2, 4, 8 … s (≤ 20 s),
  with the reply budget shrunk so the request fits. Meanwhile the pane shows
  「少しお待ちください（混み合っています）…」 (`waiting` events); the error and
  its Retry button come only when the budget is used up. Tool rounds and the
  plain streamed answer both do this. The provider's status, code and message
  go to the server log (organization id removed), never to the browser.
* **Result size.** An action result goes back to the model as JSON of at most
  `SCITEX_HUB_ASSISTANT_RESULT_CHARS` (default 2,400) characters: long lists
  keep their first items plus a count, long strings their start.
* **Errors.** The pane shows one sentence for the kind of failure
  (`rate_limited`, `too_large`, `timeout`, `unavailable`, `provider`) in the
  user's language (ja catalog) and a Retry button that sends the message again.
* **Welcome cards** (CEO 2026-12-17: the pane is a shared component, no
  app-written prompts; `ASSISTANT_STARTERS` is no longer read). Derived from
  the page app's project operations: the summary sentence in the user's
  language as title (first sentence whose script matches), a request to run it
  as the prompt, ranked by the project's state — the furthest lifecycle stage
  reached through the pane (find → register/import → extract/write/build →
  publish/validate → summary) decides which stage comes first; nothing run yet
  puts find/register first. Only the page's own app is listed. An
  operation whose verb is `build` (the app's one-call task, e.g. 「静岡県の
  経済指標を一括で作る」) leads until it has run for the project; only
  operations the Hub serves (the allowlist) are offered.
* **The page's real controls.** At send time the panel reads the visible tab
  and button labels of the page beside it (same-origin parent,
  `page-controls.ts`) as `context.page_controls`; the guide lists them as the
  only tabs and buttons the model may name.
* **Result links.** A step's link is the result's `url`, else its `pdf` or a
  `*_url` key (same-site `/apps/` only), so a made PDF opens from the step
  tag; the guide lets the model give a tool's link as returned.
* **The app's own steps only.** On an opted-in app page the tools are only
  that app's operations (they wrap Writer, Live Paper, ...); the prompt lists
  them by plain title and asks the model not to name components behind them
  unless the user asks. Rules for every tool turn (`turn.ACTION_RULES`): run
  only what was asked for or confirmed, look up before saying "missing",
  verify user-stated numbers, do rather than instruct, name no UI control that
  is not in the page information, quote returned links. Plain URLs and
  `/apps/...` paths in answers are linked (`markdown-render.linkifyText`).
* **Step names.** A step tag shows the operation's short title (its
  summary up to the first 「。」 or ". "), its status and duration; the full
  summary is the tag's hover text.
* **Refreshing the app page.** When a pane step that ran an app operation
  ends `ok`, the pane dispatches `scitex:assistant-step-done` on `window` and,
  when same-origin, on the parent window (the page beside the agent panel),
  with `detail = {package, operation, project, url?}`
  (`static/shared/ts/components/_global-ai-chat/step-events.ts`):

  ```js
  window.addEventListener("scitex:assistant-step-done", (e) => {
    const { package: pkg, operation, project } = e.detail;
    if (pkg === "seri" && project === currentProject) reloadArticles();
  });
  ```
* **Usage.** `GET /api/v1/hub/assistant-months/{YYYY-MM|current}?project=owner/slug`
  (hub operation `hub.assistant-months.get`, unbooked; in-process
  `assistant.usage.assistant_usage()`) totals the pane's model rounds,
  provider tokens and time and its action runs and time for the user's own
  project, so an app's monthly measurement can show the pane beside its steps;
  `by_model` lists `{model, provider, rounds, input_tokens, output_tokens, ms}`
  per model id, to price the tokens per model.

## 3a. The Hub's own operations, on every page

Hosted MCP serves the Hub dock (`hub.*`) beside the apps; the pane offers it
too, on every page: `assistant/hub_operations.py`. Which operations is
`SCITEX_HUB_ASSISTANT_HUB_OPERATIONS` (operation-id patterns, comma-separated;
default `hub.projects.*,hub.files.*`, so `hub.projects.validate`, the project
check, is reachable). The dock's tokens, passwords, users and spend caps are
never offered unless listed. Each call runs the dock's REST view as the user;
deletes and the dock's `update` (it replaces a file's content or a project's
visibility) wait for the user's Confirm. `hub.files.delete` and `hub.projects.reset` are never offered from here: they come from `assistant/project_operations.py`, below, with its gates and the reset's confirmation.

### Deleting a file and resetting the project

With a selected project, the pane also offers two `hub` dock operations on
any page, app pages included (`assistant/project_operations.py`). Both are
destructive, so the user confirms in the pane before they run:

| Tool | Operation | Offered when |
|---|---|---|
| `hub_files_delete` | `DELETE /api/v1/hub/files/{file_id}` | the user can edit the project |
| `hub_projects_reset` | `POST /api/v1/hub/projects/reset` | `SCITEX_HUB_PROJECT_RESET_ENABLED` is on and the user is the owner (or staff who can edit) |

`hub.projects.reset` (「初期状態に戻す」, a development aid, default off) puts
the project's files back to its first commit as one new commit
`Reset to initial state` (history kept), deletes untracked files (app outputs
under `.scitex/<app>/`; `.scitex/clew/project-id` and the Scholar library link
are kept), and archives the AI conversations about the project. It needs
`confirm` naming the project; `dry_run: true` lists what would change, with
`confirm_text` in the caller's language. Switched off it answers 404.
Code: `apps/infra/project_app/services/project_reset.py`.

## 3b. Material grades: which AI may receive a file

A project grades its materials so that a confidential source never goes to an
AI outside the deployment (operator, 2026-12-21). Generic for every app:
`apps/infra/project_app/services/grades.py`.

* **Grades**, lowest to highest: `public` < `internal` < `confidential`.
* **Where.** `.scitex/grades.yaml` in the project, a file like any other
  (versioned; editable in the file tree, over `hub.files.*`, and with
  `scitex-hub project files update <project> .scitex/grades.yaml`):

  ```yaml
  grades:
    - path: sources/              # a folder: everything inside it
      grade: confidential
    - path: "*.pdf"               # * crosses folders
      grade: internal
    - path: sources/press-release.pdf
      grade: public               # the last matching rule decides
  ```

  A path no rule matches is `internal`. A folder carries the highest grade of
  anything graded inside it.
* **Fails closed.** A grades file that cannot be read or does not validate
  (not YAML, an unknown grade, a path outside the project) makes every file
  of the project `confidential` until it is fixed.
* **Clearance.** Each destination may receive up to its `clearance`: an entry
  field in `SCITEX_HUB_ASSISTANT_DESTINATIONS`, default `internal`, so nothing
  changes until a file is graded `confidential`. The default destination's is
  `SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE` (`public` if the value is invalid).
  Give an endpoint inside the deployment `confidential`; give a public API
  `public` when only public material may leave. The pane shows it after the
  name: `Qwen · TSUBAME [confidential]`.
* **The pane's check** (`assistant/grade_gate.py`). Before an app operation
  runs, every argument naming an existing file or folder of the selected
  project is checked against the clearance of the destination serving the
  turn (a fallback is held to its own). Graded higher: the operation does not
  run, and the model and the user are told which file, its grade and the
  AI's clearance. The Hub's own `hub.*` operations return paths and metadata,
  never content, and are not checked.
* **Apps that send materials to an AI themselves** (a pipeline step, or an
  operation that reads sources it does not name) call the same check first:

  ```python
  from apps.infra.project_app.services.grades import check

  refused = check(project_root, "sources/interview-03.txt", clearance, "Groq")
  if refused is not None:
      return refused.message(language)  # which file, its grade, the AI's clearance
  ```
* `hub.files` list and get show each entry's `grade`.
* **Setting a grade.** `hub.files.grade` (`POST /api/v1/hub/files/{file_id}/grade`
  `{"grade": "confidential"}`) writes the rule for exactly that file or folder
  last in the grades file, so it decides (a folder: everything inside it).
  The same for every caller: hosted MCP `hub_files_grade`, Python
  `scitex_hub.project.file_grade`, and
  `scitex-hub project files grade <project> <path> <grade>`. It is refused
  (409 `hub.grades_file_invalid`) while the grades file does not validate: a
  broken file is fixed by hand, never overwritten. Writing the file this way
  does not keep its comments.
* **The pane's AI never lowers a grade** (`grade_gate.regrade_refusal`, every
  operation the pane runs, `hub.*` included). Otherwise it could lower a grade
  first and read the material after. Refused:
  * moving, copying or deleting `.scitex/grades.yaml` or `.scitex`;
  * creating or updating the grades file, or `hub.files.grade`, when that
    would lower any file's grade (raising stays possible: "mark sources/
    confidential");
  * a move or copy that would put any material where its grade drops.

  Each refusal tells the model and the user why. The user lowers grades
  themselves: in the file tree, over REST, or with `scitex-hub`.

## 3c. Shared SciTeX operations, chosen per app

Operator, 2026-12-21: which SciTeX tools the agent sees, may use and how is
the SciTeX system's design, configurable per app container, and never part of
one app. `assistant/shared_operations.py` offers the `scitex.apis` operations
this Hub admits (`SCITEX_API_ENABLED_OPERATIONS`, the same ones REST and
hosted MCP serve) on the pages of the apps that are given them:

```bash
# JSON: the page's app (seri for /apps/seri/...) -> operation-id patterns.
# "*" covers every page whose app is not listed, Hub pages included.
SCITEX_HUB_ASSISTANT_APP_TOOLS='{"seri": ["scholar.papers.*", "stats.tests.*"], "*": []}'
# Operations that wait for the user's Confirm (comma-separated; empty = compute.*).
SCITEX_HUB_ASSISTANT_CONFIRM_OPERATIONS='compute.*,writer.*'
```

- Empty `APP_TOOLS` offers none. It is opt-in because each offered tool's
  description is re-sent every round, and a provider's per-minute token limit
  counts it.
- A pattern can only narrow what the Hub serves: an operation missing from
  `SCITEX_API_ENABLED_OPERATIONS` never reaches the pane.
- Each call runs the operation's REST view as the user (session, project
  permission, edit rights, idempotency and metering are the endpoint's own).
- The page's own app operation of the same name is offered once.

## 3d. SciTeX tools in the project's container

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
  so relative output paths land in the project. The material-grade checks of 3b apply; a tool whose
  verb only reads needs view rights, any other edit rights.

## 3e. The open app's SKILL

Operator, 2026-12-21: an app such as SERI is mostly a SKILL, and the agent
decides the rest. `assistant/app_skill.py` reads the skill the app's package
already exports for terminal agents, for every app alike:

- **Which skill.** The `scitex_dev.skills` entry point named after the page's
  app (`/apps/<package>/`, or the module's `pip_package`; `_` may be `-`), at
  `<package dir>/_skills/<entry point name>/SKILL.md`.
- **System text.** Its `SKILL.md`, without the YAML frontmatter but with the
  frontmatter `description` first, under `## App skill: <package>`. It
  follows the app's `assistant_prompt` text, or the generic page guide when
  the app has no provider. It is cut at a line, with a note that more files
  exist, to `SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS` (default 4000), the
  heading included.
- **Tool.** `app_skill_read(name, offset=0)` returns one `*.md` file of that
  folder; `name` is an enum of the folder's files, and nothing else (no
  folder, no `..`) is read. Read-only, no project needed, offered only on a
  page whose app ships a skill. A file longer than one tool result
  (`SCITEX_HUB_ASSISTANT_RESULT_CHARS`) comes in parts with `next_offset`.
- The Hub's in-code skill registry (`llm_app/skills/registry.py`) is a
  different thing and is unchanged.

## 4. Where the code is

* `apps/infra/llm_app/assistant/destinations.py` - the list of destinations.
* `apps/infra/llm_app/assistant/serving.py` - whether the chosen destination
  is up (probe, short-gap wait, the "unavailable" line).
* `apps/infra/llm_app/assistant/transport.py` - the chat-completions client.
* `apps/infra/llm_app/assistant/actions.py` - the action registry, project
  resolution and `toolset_for` (what is offered, what is left out and why).
* `apps/infra/llm_app/assistant/hub_operations.py` - the Hub dock's operations.
* `apps/infra/llm_app/assistant/container_operations.py` (with
  `container_client.py`, `container_catalogue.py`) - SciTeX tools in the
  user's container.
* `apps/infra/llm_app/assistant/app_skill.py` - the open app's SKILL index
  and `app_skill_read`.
* `apps/infra/llm_app/assistant/availability.py` - the "not available, and
  why" texts for the model and the user.
* `apps/infra/llm_app/assistant/turn.py` - one turn: tools, then text.
* `apps/infra/project_app/services/grades.py`,
  `apps/infra/llm_app/assistant/grade_gate.py` - material grades and the
  pane's check.
* `templates/chat/partials/assistant_status.html`,
  `static/shared/ts/components/_global-ai-chat/model-badge.ts` - the switcher.
