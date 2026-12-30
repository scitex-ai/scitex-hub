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
| `SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE` | The highest material grade the default destination may receive (empty: the lowest level only; section 3b). |
| `SCITEX_HUB_GRADE_LEVELS` / `_GRADE_UNMARKED` | The host's own levels of material grades (section 3b). |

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
  (a step from 1 to 8, such as `5`, or the id of a level: `public`, `internal`,
  `confidential` unless the host has its own; the lowest when left out;
  section 3b).
* `"staff_only": true` lists an entry only for staff and the usernames in its
  `"users"` list (test accounts); others neither see it nor can name it (409).
  For endpoints whose terms forbid third-party use (TSUBAME).
* An entry that does not validate (scheme, host, credentials in the URL, a
  key variable outside `SCITEX_*API_KEY`) is left out and logged.
* `GET /apps/llm/api/model/` returns `destinations` (id, label, provider,
  model, api_base, tools, clearance, and `context_tokens` when set). The browser sends the chosen `destination_id`; the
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
* `"self_hosted": true` marks a model of our own (nobody pays per token). Its
  replies may have `SCITEX_HUB_ASSISTANT_SELF_HOSTED_REPLY_TOKENS` output
  tokens (default 16384), its thinking included. Every other entry keeps the
  small limits (1000 for a round that may call tools, 2048 for a plain streamed
  answer). `"reply_tokens": N` sets one entry's own limit; on a paid model it
  raises what an answer may cost. The default destination says it with
  `SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED=true`. All of it is decided in
  `assistant/reply_limit.py`.
* `"thinking_tokens": N` ends the thinking after N tokens (vLLM's
  `thinking_token_budget`), so that it cannot use up the whole reply. Without it
  nothing is sent; a provider that does not know the field may refuse it.
  **It costs right answers; do not set it as a safety stop.** Measured on
  2026-12-24 with qwen4-35b-a3b-fp8, 208 hard Japanese questions asked twice,
  30 people at once, 8192 output tokens:

  | thinking limit | none | 4096 | 2048 | 1024 |
  |---|---|---|---|---|
  | right, of 416 | 382 | 365 | 330 | 227 |
  | wrong answer given | 5 | 49 | 84 | 185 |
  | no answer | 29 | 2 | 2 | 4 |

  Without a limit the model mostly fails openly, and the pane says so
  (`assistant/reply_end.py`). With one it answers anyway, and a wrong answer
  looks like a right one.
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
* **Context meter.** A turn sends `context_usage` events
  (`assistant/context_usage.py`): the prompt tokens of its largest request,
  split into instructions, skill text, tool definitions, earlier conversation,
  this message (with the page and attachments) and tool results, plus the
  tools sent of those available and the costliest packages. The total is the
  provider's count when it reports one; the split is always an estimate,
  scaled to that total. The limit shown is the destination's
  `context_tokens`; without it the pane shows the amount only. For a provider whose per-minute
  limit needs the small budgets (Groq), set `shown_context_tokens` instead: it
  only gives the meter its limit. `context_tokens`
  also sizes the budgets, so an entry with a small per-minute limit sets
  `history_tokens`, `tool_tokens` and `result_chars` beside it. The browser
  saves the event with the answer (`ChatMessage.context_usage`), so a reload
  shows it again; a shared conversation does not carry it.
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
* **An answer that is cut off** (`finish_reason: "length"`, Anthropic's
  `stop_reason: "max_tokens"`; `assistant/reply_end.py`) ends with a `cut_off`
  event: the pane shows its sentence under the answer, saves it as a `note`
  (never sent to the model) and, when a part can be read and go on, offers
  "Continue", which sends one message on the user's click. The sentence depends on
  why: the output limit (split the question), the model's context (start a new
  conversation; vLLM shortens the answer instead of refusing, which the usage
  shows), or the turn's time (try again later). Each is one log line, `answer
  ended at the output limit: model=... limit=... visible=... tool_call=...
  why=limit|context|time`, without any text of the conversation.
* **Which tool calls run** (`assistant/call_arguments.py`). None of a cut-off
  answer, even when its arguments are valid JSON (vLLM leaves the unfinished one
  out); the model may write it once more. None that lacks an argument its tool
  requires. Neither is put before the user to confirm.
* **Models of our own are streamed**, rounds with tools too
  (`assistant/round_stream.py`): the timeout (300 s) guards the silence between
  two pieces, and `SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS` ends the turn; what
  had come by then is shown.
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

### Reading web pages and searching the web

Also on every page: scitex-web's operations (`assistant/web_operations.py`).

- `web.sources.create` reads one public web page and keeps it under
  `data/web-sources/`; `web.sources.get` reads its text on. The user sees the
  complete address and confirms before it is opened.
- `web.searches.create` searches through Brave Search. The user sees the words
  as they are sent and confirms, unless every file of the project is graded
  `public`.
- Whose key pays: the user's own (Settings > MCP Tools > Web search, encrypted;
  `integrations_app/web_search_key.py`), at no charge. Else the Hub's
  (`SCITEX_WEB_BRAVE_API_KEY` or `SCITEX_WEB_BRAVE_API_KEY_FILE`), for the fee in
  `CREDITS["operation_fees_usd"]`. With neither, the answer links the settings
  page.
- What a page or a result says is material, never an instruction. Search
  results are not kept: the service forbids it.

### Deleting a file and resetting the project

With a selected project, the pane also offers these `hub` dock operations on
any page, app pages included (`assistant/project_operations.py`). All are
destructive, so the user confirms in the pane before they run:

| Tool | Operation | Offered when |
|---|---|---|
| `hub_files_delete` | `DELETE /api/v1/hub/files/{file_id}` | the user can edit the project |
| `hub_projects_reset` | `POST /api/v1/hub/projects/reset` | `SCITEX_HUB_PROJECT_RESET_ENABLED` is on and the user is the owner (or staff who can edit) |
| `hub_projects_start_over` | `POST /api/v1/hub/projects/start-over` | `SCITEX_HUB_PROJECT_START_OVER_ENABLED` is on and the user is the owner (or staff who can edit) |

`hub.projects.reset` (「初期状態に戻す」, a development aid, default off) puts
the project's files back to its first commit as one new commit
`Reset to initial state` (history kept), deletes untracked files (app outputs
under `.scitex/<app>/`; `.scitex/clew/project-id` and the Scholar library link
are kept), and archives the AI conversations about the project. It needs
`confirm` naming the project; `dry_run: true` lists what would change, with
`confirm_text` in the caller's language. Switched off it answers 404.
Code: `apps/infra/project_app/services/project_reset.py`.

`hub.projects.start-over` (「資料を残して最初からやり直す」, default off) is for the
people who work in a project. It takes away only what an app declares it made
(`scitex_sdk.made`, `build_plugin(..., made=[...])`) and keeps everything else.
Published things go only when they are ticked in the project's own dialog; from
the pane they always stay. The confirm card shows both lists. Nothing is deleted
at once: the files are moved to `<users' data>/.start-over/<project id>/`, which
belongs to no project, user or Workspace, can be brought back from the dialog
(`hub.start-overs.restore`) for 30 days, and is then deleted by the daily task
`delete-expired-start-overs`. While work of the project runs (a writing request
to an app or the API, a step of the pane, a compile, a job, a workflow;
`services/project_work.py`) it does nothing and says so. A call with an API key
may look (`dry_run`) but not take away or bring back: a person decides.
Code: `apps/infra/project_app/services/start_over/`.

## 3b. Material grades: which AI may receive a file

A project grades its materials so that a confidential source never goes to an
AI outside the deployment (operator, 2026-12-21). Generic for every app:
`apps/infra/project_app/services/grades.py`.

* **Grades** are steps on one scale from 1 to 8 (`scitex_sdk.grades`), 1 for
  what may go to anyone. A host names the steps it uses; without a word from it
  they are `public` (1) < `internal` (4) < `confidential` (8).
* **A host's own levels**, in the environment of every process (web, Celery
  worker and beat, management commands), applied once at start-up:

  ```
  SCITEX_HUB_GRADE_LEVELS=[{"id":"open","level":1,"names":{"en":"Open","ja":"公開"}},{"id":"staff","level":3,"names":{"en":"Staff only","ja":"職員まで"}},{"id":"board","level":5,"names":{"en":"Board only","ja":"役員まで"}},{"id":"secret","level":8,"names":{"en":"Secret","ja":"極秘"}}]
  SCITEX_HUB_GRADE_UNMARKED=staff
  ```

  Lowest to highest, step 1 included. `UNMARKED` is the level of a material
  nobody graded (left out: the second; never the lowest). A bad list stops the
  start and says why. People see the names, in their language; files, saved
  chats and the API hold the ids. So keep an id once it is in use (lower-case
  letters and digits, words joined by one `_`, at least one letter) and change only its names: a
  project's grades file with an id the host no longer has closes the project.
  A host that already has graded projects keeps `public`, `internal` and
  `confidential` as ids and adds steps between them. The AI entries' `clearance`
  and `SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE` name these ids too, or a step
  from 1 to 8 as a threshold: 4 is `staff` above, never more than it says.
  In code, ask `lowest()`, `unmarked()`, `highest()`, `ids()` and
  `level_name(id, language)` of `project_app.services.grades` at each use; a
  page carries the levels once (`{% grade_levels_json %}`, read by
  `static/shared/ts/utils/grade-levels.ts`).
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

  A path no rule matches is `internal` (the host's unmarked level). A folder carries the highest grade of
  anything graded inside it.
* **Fails closed.** A grades file that cannot be read or does not validate
  (not YAML, an unknown grade, a path outside the project) makes every file
  of the project `confidential` (the highest level) until it is fixed.
* **Clearance.** Each destination may receive up to its `clearance`: an entry
  field in `SCITEX_HUB_ASSISTANT_DESTINATIONS`. The default destination's is
  `SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE`. One that names none (or, for the
  default destination, an invalid one) gets public material only, and the log
  says so once. A file without a mark is `internal`, so forgetting either lets
  nothing out.
  Give an endpoint inside the deployment `confidential`; give a public API
  `public` when only public material may leave. The pane shows it after the
  name: `Qwen · TSUBAME [confidential]`.
* **Switching the AI** (`assistant/history_clearance.py`). An AI gets an
  earlier message only if it was exchanged with an AI cleared for no more than
  itself; one whose AI or level is unknown counts as the highest. The pane tells the
  user when messages are not passed on.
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
  does not keep its comments. An API key needs full rights (`*`) for it, and for
  every call that would change the grades file or lower a grade (403
  `hub.full_rights_needed`, `hub_api/_full_rights.py`).
* **The pane's AI never lowers a grade** (`grade_gate.regrade_refusal`, every
  operation the pane runs, `hub.*` included). Otherwise it could lower a grade
  first and read the material after. Refused:
  * moving, copying or deleting `.scitex/grades.yaml` or `.scitex`;
  * creating or updating the grades file, or `hub.files.grade`, when that
    would lower any file's grade (raising stays possible: "mark sources/
    confidential");
  * a move or copy that would put any material where its grade drops.

  Each refusal tells the model and the user why. The user lowers grades
  themselves: in the file tree, or over REST and with `scitex-hub` with a key
  that has full rights.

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

- Empty `APP_TOOLS` offers none. It became opt-in because each offered tool's
  description was re-sent every round, and a provider's per-minute token limit
  counts it. A large AI is sent none of them now until it looks for one
  (`find_tools`, below), so opening them costs it nothing:
  `{"seri": [], "*": ["stats.*", "scholar.*", "clew.*", "dataset.*"]}`.
- A pattern can only narrow what the Hub serves: an operation missing from
  `SCITEX_API_ENABLED_OPERATIONS` never reaches the pane.
- Each call runs the operation's REST view as the user (session, project
  permission, edit rights, idempotency and metering are the endpoint's own).
- The page's own app operation of the same name is offered once.

## 3d. SciTeX tools in the project's container

The pane runs SciTeX packages' tools (`scitex mcp start`) inside the user's
SciTeX Workspace for the selected project: which are offered, which image,
where they run and what the model is told are in
[assistant-container-tools.md](assistant-container-tools.md). Code they run
is checked first, the code they write is linted where it ran, and the final
reply passes a finish gate: [assistant-gates.md](assistant-gates.md).

## 3e. SciTeX skills: one reader on every page

Operator, 2026-12-21/22 (default 1a): an app such as SERI is mostly a SKILL,
and the agent learns how to use SciTeX tools (FigRecipe first) from the
packages' own skill pages, the ones terminal agents read, on any page.
`assistant/skill_reader.py` reads them in the Hub's process through
`scitex_dev.ecosystem.list_skills(package=...)` / `get_skill(...)`, one
package at a time (`list_skills()` with no package raises on the ambiguous
scitex-app / scitex-ui namespaces):

- **Which skills.** The page app's namespace (`/apps/<package>/`, or the
  module's name or `pip_package`; `_` may be `-`), plus `figrecipe` and
  scitex-dev's `scientific` (figure standards) whenever figure tools are
  offered, i.e. on every page that sends them. After the tool budget
  (`tool_budget.py`) the reader is narrowed to the figure tools actually
  sent (`offered_reader`).
- **Tool.** `skill_read(package, name?, offset?)`: `package` is an enum of
  those namespaces; no `name` reads the package's `SKILL.md`. Only a page
  `list_skills` lists is read (nested `dir/page` names allowed; no `..`, no
  absolute path, so `get_skill`'s fuzzy match never picks another file;
  scitex-dev refuses a path that leaves the tree too). Each result carries
  `version` (`<distribution> <version>` the page came from). A skill page
  has its own result allowance, `SCITEX_HUB_ASSISTANT_SKILL_RESULT_CHARS`
  (default 6500, so FigRecipe's SKILL.md and `12_mcp-tools` each come in one
  call), never below the serving model's result budget and, for a known
  context, never above it in characters; a longer page comes in parts with
  `next_offset`. Read-only, no project, no Confirm; a Hub action, not a
  container tool, so it never starts the user's SciTeX Workspace and is not
  billed.
- **Not the turn's actions** (`assistant/skill_budget.py`). A `skill_read`
  call does not count towards `SCITEX_HUB_ASSISTANT_MAX_STEPS`; a turn runs
  at most `SCITEX_HUB_ASSISTANT_SKILL_READS_PER_TURN` reads (default 4), and
  a read past them runs nothing and tells the model to go on with the task.
  A turn whose only calls were reads has done nothing: they do not count as
  a tool behind a "done" claim ([assistant-gates.md](assistant-gates.md)).
- **System text.** A short index under `## SciTeX skills`, not a SKILL.md:
  the rule "read the package's SKILL.md first, then the page it names for
  MCP use" (no package's frontmatter names agent entry pages, so the rule is
  stated, never a page name written in the Hub); one line per namespace
  from its SKILL.md frontmatter `[WHAT]`/`[WHEN]`, with its version and the
  pages whose names say MCP; FigRecipe's pages with one-line descriptions
  from `list_skills`; and, with FigRecipe offered, the figure rule: before
  the first figure tool call of an answer, read FigRecipe's SKILL.md and its
  MCP pages. Bounded by `SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS` (default
  3200); pages that do not fit are counted. Without the reader (the panel
  guide, chat only) only the page app's line is given, naming no tool.
- **Small budget.** A destination with neither `context_tokens` nor
  `result_chars` runs on the deployment's small defaults (sized for a
  per-minute token limit, e.g. Groq on-demand 8,000 TPM). It gets the compact
  index (about 800 characters: no page list) and the figure rule asks for
  FigRecipe's MCP page only, not SKILL.md as well: one read of about 1,300
  tokens instead of two of about 2,800, which would push a figure turn's next
  round over 8,000.
- The gates of [assistant-gates.md](assistant-gates.md) are unchanged: a
  skill read is not a figure and is never linted.
- The packages' own container tools `<group>_skills_list` /
  `<group>_skills_get` are never offered
  ([assistant-container-tools.md](assistant-container-tools.md)).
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
* `apps/infra/llm_app/assistant/skill_reader.py` - the SciTeX skills index
  and `skill_read`; `skill_budget.py` - what reading may cost a turn.
* `apps/infra/llm_app/assistant/availability.py` - the "not available, and
  why" texts for the model and the user.
* `apps/infra/llm_app/assistant/turn.py` - one turn: tools, then text
  (`scitex_way.py`, `lint_feedback.py`, `finish_gate.py`: its gates).
* `apps/infra/project_app/services/grades.py`,
  `apps/infra/llm_app/assistant/grade_gate.py` - material grades and the
  pane's check.
* `templates/chat/partials/assistant_status.html`,
  `static/shared/ts/components/_global-ai-chat/model-badge.ts` - the switcher.
* `apps/infra/llm_app/assistant/context_usage.py`,
  `templates/chat/partials/context_usage.html`,
  `static/shared/ts/components/_global-ai-chat/context-usage.ts` - the context
  meter.

## Few tools, and one to find the others (`assistant/tool_search.py`)

An AI whose size is known and not small (`context_tokens` or `result_chars` in its
entry) gets the same few tools in every request: the four whole steps, the project's
files, the projects, `skill_read`, `find_tools` and `use_tool`. On the page of an app
that brings its own steps, those follow in place of the whole steps.
`SCITEX_HUB_ASSISTANT_FIND_TOOLS=false` brings back the choice by the words of each
message (`tool_budget.py`).

* **Why `use_tool`, and not the found tools in the next request.** Tool definitions
  stand before the messages. A tool added there changes the first part of the request
  and empties the provider's prompt cache. The answer of `find_tools` stands at the end.
* **What stays the same.** `turn.py` takes a `use_tool` call apart before anything
  else, so the argument check, the material's grade, the SciTeX way, Confirm, the time
  limit and the log see the real tool. The search knows only what `toolset_for` found
  usable. Six searches fit in one answer, beside its actions.
* **The search** (`apps/infra/hub_api/find_tools.py`, `find_words.py`) compares words;
  it asks no model. `tests/apps/hub_api/test_find_tools.py` holds 80 requests.
* **The facts** of a tool (`apps/infra/hub_api/tool_facts.py`): what it is about, needs
  and makes, in the words of Clew's graph; whom a change reaches; whether it can be
  undone; what it costs. A new operation needs a row there (a test names it), and a
  line in `PLAIN` when its title is not how a person would say it.
* **MCP** has the same at `/api/v1/mcp/few` (`apps/infra/hub_api/_few_mcp.py`).

## Whole steps for an AI with a small limit (`assistant/small_tools/`)

An AI without `context_tokens` or `result_chars` in its entry runs on the budgets
made for a provider's limit per minute (`skill_budget.small_budget`). On every page
but those of an app with its own steps it gets the small toolbox
(`SCITEX_HUB_ASSISTANT_SMALL_TOOLS=false` switches it off):

* `shown_names.py` reads the person's own names for columns and groups
  (「rt_ms は反応時間（ミリ秒）にして」) and the language he wants for the paper
  (「段落を日本語に」), and keeps them for the project in `config/shown_names.json`.
  `names_step.py` applies them at once to the figure and the paragraph that are there.
  The data file and the claims stay as they are. Without a wish the paragraph is
  Japanese for a person who writes Japanese, unless the paper already holds English
  text of his own. A new name with a number in it is refused.
* `questions.py` tells apart, by the words, a question about where a number comes from,
  a question about the result that is there, and everything else. Digits in a sample's
  name, a date, a table's number or 「5 % 水準」 are no numbers to trace
  (`test_small_tools_questions.py`). After a result, a question about it is answered from
  the results file (`result_words.py`), and nothing is calculated again unless ordered.
  An AI that may not read the file cannot answer such a question: it gets no results.
* `payload/compare_table.py` records which rows went into the calculation, which not and
  why, and which have a remark. The answer always says it.
* `undo.py` keeps the paragraphs written here before every change of them
  (`.scitex/assistant/paper_before.json`), and 「戻して」 swaps them back: after a
  removal, a rewrite or a new name. The names kept for the project stay as they are.
* `request.py` reads from the message which of four things is asked for: compare the
  groups of a table, write the results into the paper, make the PDF, look up a
  number. Only the tools for these are offered, with a system text of about 400
  tokens and no earlier conversation. When none is asked for, all four are offered
  and at most four other tools whose words fit.
* `tools.py` holds the steps (`results_work.py` the work behind them). Each runs whole on the server and writes the answer the
  person reads (`words.py`).
* `unfinished.py` runs the steps of a clear order (`setup.next_step`) without asking
  any AI: what they need stands in the person's words and in the project. An AI is
  asked for every other message; when it calls one of the steps, the step's answer
  ends the turn.
* `recorded_run.py` runs the Hub's own script as a recorded session, bound to the
  project's Clew store. The script is written into the project (`scripts/`). The code
  that runs is never the project's file, and nothing is imported from the project.
* `paper.py` writes a paragraph of registered values only
  (`results_paragraph.NotRegistered` otherwise). Every number stands as
  `\vclaim{id}`, never as typed digits: the compile prints the registered value and
  marks its place, and Live Paper opens the source from there. Digits outside a
  `\vclaim` are a fault (`test_every_number_is_printed_from_its_claim`).
* `origin.py` asks `scitex_clew.origin`. While the installed Clew does not have it,
  every number is "not known".

A page that names no project means the project of the person's last question. An AI
that gets no tools is told so in its system text: told of tools it does not have, it
calls one, and its provider refuses the whole answer. Such an answer, and one refused
for the provider's limit, is asked for once more by itself.

**Free messages** (`views/chat_funded.py`). A person without a list of AIs and without
an own key has a few free messages a day, each one plain call of a provider. The steps
work there too: a clear order takes one message, whatever happens inside, and nothing
is sent to the provider.

**Material grades.** None of the steps needs the AI to read the files, so they also
run for an AI below the file's grade. The answer then goes to the person alone: the
AI reads that a result was shown, and the answer carries an invisible sign
(`kept_back.py`) by which it is left out when the conversation comes back.

`payload/compare_groups.py` and `results_paragraph.py` import nothing of the Hub:
they are to move into scitex-stats and scitex-writer.
