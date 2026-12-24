# ADR-0005: Assistant pane — capabilities, user-selected context, and context accounting

- **Status:** Proposed
- **Date:** 2026-12-17
- **Driver:** Operator requirements of 2026-12-17 for the right-hand AI pane
  (the "assistant pane", `_global-ai-chat`).

## Core rules

**Rule 1 — parity.** *Whatever a user can do on a page, the agent can do
too, through a defined per-page API / MCP surface: the same permissions as the
user, and destructive actions still confirmed.*

**Rule 2 — no duplicated logic.** The pane uses the leaf packages and the Hub
keeps no copies of them: `scitex_genai.conversation` for history and token
accounting, and scitex-sdk manifests and `ApiOperation`s for capabilities.
The Hub wires them together and renders the result.

**Primitives first** (operator). Each leaf package already ships client
commands, MCP tools and skills, and its APIs are defined in the SDK
(`ApiOperation`). The pane **hands those primitives to the agent**. It does not
use hand-written glue per app, which would neither scale nor stay stable. That
is Rule 2 applied to capabilities.

**Four ingredients** (operator). With all four, the agent understands what the
open app can do:

1. **Which apps it uses.** Tell the agent which apps the current app depends
   on (e.g. SERI uses Writer, Live Paper and Clew). This is the manifest's
   `uses` list (D1).
2. **Their data.** Give the agent access to those apps' data through their own
   operations (D1).
3. **The project login.** Always carry it: every call runs as the user, on the
   selected project (D2).
4. **Permissions.** Enforce them: offer only what the user may do, with REST
   as the authority and destructive actions confirmed (D2).

**Shortest path.** The agent does not replay the UI click by click. It calls
the operation that gets the user's work done in the fewest steps, for example
one `build` call rather than five clicks. Parity is about *capability*, not
about imitating the UI.

**Cache-friendly prompts.** Switching pages changes the tool and context set.
Without care, this breaks the provider's prompt cache on every navigation. The
request is ordered so that the **prefix stays stable** (D4a).

Every decision below traces back to these rules:

| Decision | Rule 1: parity | Rule 2: no copies |
|---|---|---|
| D1 capability manifest + one resolver | The manifest **is** the per-page surface: what the user can do on the page, exposed as operations / MCP tools | Capabilities are declared once, in the SDK manifest and `ApiOperation`. The pane and hosted MCP share one source, and `project_api_tools.py` is retired |
| D2 login and permission checks | Same permissions as the user (the REST view as that user, collaborator projects included); destructive and exposing verbs confirmed | Uses the Hub's one project resolver (`find_accessible_project`), not a pane copy |
| D3 context preferences / D5 picker | Decides what the agent **sees** of that surface. It can only narrow it, never go past what the user may do | Item ids are the manifest's ids |
| D4 accounting / D5 meter | Shows the user what the agent is given | `scitex_genai.conversation` owns history and accounting; the Hub's copies are deleted |
| D6 SAC | Decides **where** the agent runs; the surface and permissions stay the same | The same resolver output, delivered as a scoped hosted-MCP token |
| D4a cache-friendly order | Lets the agent keep the whole surface without slowing down on navigation | The order is one function, shared by in-process and SAC |

## Context

### The four requirements

1. **Reach what the page can do.** The pane must know what the current page /
   app can do *and actually be able to call it*. Today the agent sometimes
   answers that it "cannot reach" a project tool. This needs login, permission
   control, and a per-app definition of which APIs / MCP tools / skills are
   handed to the AI.
2. **User-selected context.** Per app, the user chooses what context the AI is
   given: opt-in with select-all, stored as preferences in the database, with
   global settings and per-chat settings (per-chat overrides global).
3. **Always show context usage.** % of the serving model's window used (from
   an empty start), a visible notice when trimming/compaction happens, and the
   remaining quota when it is known.
4. **Ideally, the agent runs inside scitex-agent-container (SAC).**

### Current state (develop @ 1555b7dfa)

**Server turn.** `apps/infra/llm_app/views/chat_managed.py::_managed_turn`
checks that the chosen destination is up (`assistant/serving.py::serving_events`;
since 2026-12-22 a down one ends the turn, never another model),
builds an `ActionContext` (`_action_context`), asks
`assistant/actions.py::actions_for(ctx)` for the tools (only when
`entry.tools`), builds the messages (`_chat_messages`) and streams
`assistant/turn.py::assistant_events`. Each model round and action is logged as
`models.AssistantStep` (tokens, duration, confirm token).

**Where the pane's tools come from** (`assistant/actions.py::actions_for`):

- On an `/apps/<package>/` page whose package is listed in
  `SCITEX_HUB_CHAT_PROJECT_API_PACKAGES` (env, **empty by default**,
  `config/settings/settings_host_services.py`):
  `assistant/app_operations.py::operation_actions` offers that package's
  **project-scoped** `scitex.apis` operations, taken from
  `scitex_sdk.app.api_serve.admitted_plugins()` (trusted distributions ∩
  `SCITEX_API_ENABLED_OPERATIONS`, default deny,
  `config/settings/settings_api_tier.py`). When that list is non-empty it
  **replaces** every other action.
- Elsewhere: the hand-written action modules in
  `SCITEX_HUB_ASSISTANT_ACTION_MODULES` (`writer_app.assistant_actions`,
  `live_paper_app.assistant_actions`; `docs/development/assistant-actions.md`).
- A second, parallel implementation exists for the older chat path:
  `apps/infra/llm_app/services/project_api_tools.py` (used by
  `services/llm_service.py`), with its own selection and its own
  project-from-URL parsing.

**Where hosted MCP's tools come from** (`config/urls_v1.py::mcp_endpoint`, and
the OAuth connector sign-in of #1606 in `apps/infra/auth_app/oauth_connectors/`):
`admitted_plugins([HUB_REF]) + admitted_plugins()` — the Hub dock (`hub.*`:
`hub.projects.*`, `hub.files.*`, `hub.reviews.*`, …) **plus** every admitted
leaf, filtered by the caller's scopes and tier. So a remote MCP client and the
pane see two different tool sets built by two different code paths.

**Project resolution.** `assistant/actions.py::resolve_project` →
`views/chat_prompt.py::_owned_project_slug` accepts only a bare slug or
`<the user's own username>/<slug>`, and filters `Project.objects.filter(owner=user, …)`.
The Hub already has the canonical resolver,
`apps/infra/project_app/services/project_scope.py::find_accessible_project`,
which accepts every identifier form the SDK hands out (`owner/slug`,
`owner~slug`, `prj_<hex>`, bare slug) and includes collaborators
(`accessible_projects`). The pane does not use it.

**Destinations.** `assistant/destinations.py`: a destination only gets tools
when it is marked `tools: true`; the SDK default destination is governed by
`SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS` (**false by default**,
`config/settings/settings_chat.py`). `context_tokens` / `history_tokens` per
entry exist since #1635.

**History budget (#1635).** `destinations.AssistantDestination.history_budget`
and `views/chat_prompt.py::_history_messages` / `estimate_tokens` trim the
browser-sent history to the serving destination's budget (oldest first,
silently). The same logic now also exists as `scitex_genai.conversation`
(scitex-genai #125: `estimate_tokens`, `history_budget`, `fit_history`,
`switch_note`, `Conversation`). scitex-hub does not depend on scitex-genai;
the code is duplicated. Nothing reports to the user how much of the window is
used, or that turns were dropped.

**Front end** (`static/shared/ts/components/_global-ai-chat/`): `context.ts`
reads the active project (`?project=` first, then the header selector) and
`data-ai-hint` page hints; `model-badge.ts` shows the destination;
`config-mode.ts` / `config-limits.ts` / `config-skills.ts` render the Config
tab (daily limits live on `LLMConnection`); `request-error.ts` shows a lost
login (#1635). There is no context picker and no usage meter.

**Preferences / sessions.** `models.ChatSession` / `ChatMessage` hold named
conversations; there is no per-user or per-chat assistant preference model.

**SAC.** scitex-agent-container already mounts in the Hub as
`/apps/agent-container/` (`config/settings/_optional_apps.py`,
`scitex-agent-container/docs/hub-integration-contract.md`) and exposes
long-lived agents with an inbound turn endpoint `POST /v1/turn` (skill
`17_inbound-turn-endpoint`), reachable through `sac listen`.

### Root cause of "the agent says it can't reach the project tool"

The pane's tool list is assembled by `actions_for` from a **narrower and
different source** than the one that serves the same operations over REST and
hosted MCP, and every gate fails **silently** (the tool is simply absent, the
model is not told why, and the system prompt still describes the page — so the
model "knows" the capability but has no tool for it). Concretely, any one of
these removes a project operation from the pane:

1. **Project not resolved → zero project tools.** `resolve_project` is
   owner-only and parses only `slug` / `<me>/slug`. A collaborator's project,
   or a page whose `?project=` carries another identifier form the Hub accepts
   everywhere else (`owner~slug`, `prj_<hex>` — what `hub.projects.create`
   returns), yields `project=None`; `operation_actions` then returns `[]` and
   every `needs_project` action is dropped. SERI's run links carry
   `?project=<owner>/<slug>`: they work for the owner and give a collaborator
   zero tools on the same page.
2. **The Hub dock is never offered.** `operation_actions` calls
   `admitted_plugins()` without `[HUB_REF]`, so `hub.projects.get`,
   `hub.projects.validate` (the "project check"), `hub.files.*` etc. — which
   hosted MCP serves — never reach the pane on any page.
3. **Page-segment scoping.** Only the page's own `/apps/<package>/` operations
   are offered, only if the package is in `SCITEX_HUB_CHAT_PROJECT_API_PACKAGES`
   (empty by default), and only `project_scoped` ones; on an opted-in page they
   *replace* the Writer/Live Paper actions. Clew's `clew.claims.validate` is
   therefore unreachable from the SERI page even though it is enabled.
4. **Destination without tools.** With `tools` false (the default for the SDK
   destination), `actions_for` is not even called.

## Decision

### D1 — One toolset resolver, fed by a per-app capability manifest (req. 1; Rules 1, 2)

**One resolver.** New `apps/infra/llm_app/assistant/toolset.py::resolve_toolset(ctx)`
replaces `actions_for`'s selection logic and `services/project_api_tools.py`.
It returns a `Toolset`:

```python
@dataclass(frozen=True)
class Toolset:
    actions: list[AssistantAction]          # what the model is given
    skills: list[str]                       # skill ids injected as context
    context_items: list[ContextItem]        # selectable context (D2)
    unavailable: list[Unavailable]          # (name, reason) — never silent
```

Candidate operations come from the **same source as hosted MCP**:
`admitted_plugins([HUB_REF]) + admitted_plugins()`. `SCITEX_API_ENABLED_OPERATIONS`
stays the outer bound (default deny) — the pane can never offer more than REST
and hosted MCP serve.

**Capability manifest.** Which of those operations, MCP tools and skills an app
hands to the AI is declared by the app, in its scitex-sdk app manifest
(`manifest.json`, validated by `scitex_sdk.app.validator`), under a new
`assistant` block:

```json
"assistant": {
  "uses": ["writer", "live-paper", "clew"],
  "operations": ["seri.survey-runs.*", "clew.claims.validate", "hub.projects.get"],
  "skills": ["seri/01_workflow"],
  "context": [
    {"id": "page",          "label": "This page",           "default": true},
    {"id": "project-files", "label": "Project file list",   "default": false},
    {"id": "run-results",   "label": "Latest run results",  "default": false}
  ]
}
```

- `uses` names the apps this app is built on (ingredient 1). The resolver
  adds each one's manifest-declared read operations and skills, and tells the
  model in one line that "this app uses Writer, Live Paper, Clew". The model
  then reaches their data through their own primitives (ingredient 2), with
  no glue code.
- `operations` are operation-id patterns (the `ApiOperation` stays the SSOT
  for name, schema, verb, scope, `project_scoped`); MCP tool names are derived
  (`op.mcp_name`), never written twice.
- **Absent block → today's behaviour**: the app's own project-scoped
  operations. A Hub-wide baseline (`hub.projects.get`, `hub.files.list`,
  `hub.files.get`, read-only) is offered on every page with a project.
- On an app page the app's operations are **added to**, not substituted for,
  the baseline; the hand-written Writer/Live Paper action modules are migrated
  to `scitex.apis` operations over time and then retired.
- `SCITEX_HUB_CHAT_PROJECT_API_PACKAGES` remains as a deployment kill-switch
  until every pane-enabled app ships a manifest block, then is deprecated.

### D2 — Login and permission checks (req. 1; Rule 1)

- **Login required for tools.** Anonymous users get no tools (unchanged); a
  lost login is shown (`request-error.ts`, #1635).
- **Project** is resolved only with `find_accessible_project(user, ref)` —
  owner *or* collaborator, every identifier form. `_owned_project_slug` stays
  only for filesystem-path injection (`_inject_project_root`, owner-only by
  design).
- **Pre-filter (offer only what can succeed).** Before an operation is offered:
  its scope is in the caller's scopes (`SCITEX_API_CALLER` /
  `accounts_app/services/api_caller.py`), its tier admits the user, and, if
  `project_scoped`, a project is resolved. The REST view remains the
  **authority** on every call (project access, CSRF, scopes, rate limits,
  idempotency, metering — as `app_operations.run_operation` does today); the
  pre-filter only prevents offering tools that would 403.
- **Never silent.** Each excluded candidate becomes an `Unavailable(name,
  reason)` with a reason code: `not_enabled`, `not_in_manifest`,
  `no_project`, `project_not_accessible`, `scope_missing`,
  `destination_without_tools`, `user_deselected`. The system prompt gets one
  line listing the unavailable ones with their reasons, so the model says
  "select a project first" / "this model cannot run tools" instead of "I
  can't reach it". The same list is served for support as hub operation
  `hub.assistant-toolsets.get` (`?page=&project=`, the caller's own toolset).
- **Confirmation** of destructive / exposing verbs (`app_operations.confirm_verbs`,
  `exposing_verbs`, `turn.py`) is unchanged and applies to every newly
  reachable operation, Hub dock included.

### D3 — Context preferences: data model and precedence (req. 2; Rule 1: what the agent sees)

Two tables in `llm_app`:

```python
class AssistantContextPreference(models.Model):   # global, per user × app
    user       = FK(auth.User, on_delete=CASCADE)
    app        = CharField(max_length=64)          # manifest slug, "hub" for the baseline
    select_all = BooleanField(default=False)
    selected   = JSONField(default=list)           # item ids, e.g. "op:seri.survey-runs.run",
                                                   # "skill:seri/01_workflow", "ctx:project-files"
    updated_at = DateTimeField(auto_now=True)
    class Meta: unique_together = ("user", "app")

class AssistantChatContext(models.Model):         # per chat override, per session × app
    session    = FK(ChatSession, on_delete=CASCADE, related_name="context_overrides")
    app        = CharField(max_length=64)
    select_all = BooleanField(default=False)
    selected   = JSONField(default=list)
    updated_at = DateTimeField(auto_now=True)
    class Meta: unique_together = ("session", "app")
```

**Precedence**, per (user, chat, app), resolved server-side in `resolve_toolset`:

1. an `AssistantChatContext` row for this chat and app → it wins, wholly
   (no merging of lists — what the user sees in "this chat" is what is sent);
2. else the `AssistantContextPreference` row for this user and app;
3. else the manifest's `default: true` items (opt-in: everything else is off).

`select_all=True` means "every item now **and items added later**"; it is a
flag, not an expanded list. Unknown ids (an operation removed from a manifest)
are ignored and dropped on next save. Selection can only **narrow** the toolset
of D1/D2 — never widen past the manifest, `SCITEX_API_ENABLED_OPERATIONS`, or
the user's permissions. The browser sends the chat's session id; it never sends
the toolset itself.

API (session auth + CSRF): `GET/PUT /api/assistant/context/<app>/` (global) and
`GET/PUT/DELETE /api/assistant/sessions/<id>/context/<app>/` (per chat;
`DELETE` = "use my defaults").

### D4 — Context accounting lives in `scitex_genai.conversation` (req. 3; Rule 2)

`scitex_genai.conversation` owns token accounting; the Hub only displays it.
Add to scitex-genai:

```python
def account(messages, *, tools=(), context_tokens=0, reserve_tokens=...,
            history_tokens=0) -> ContextReport: ...

@dataclass(frozen=True)
class ContextReport:
    system: int; tools: int; history: int; prompt: int   # estimated tokens per part
    total: int; window: int                               # window 0 = unknown
    percent: float | None                                 # None when window unknown
    kept_turns: int; dropped_turns: int                   # trimming, from fit_history
    compacted: bool                                       # reserved for summary-compaction
    measured_prompt_tokens: int | None                    # provider usage, when returned
```

- "From an empty start": the percentage counts *everything sent* (system text,
  tool schemas, history, the new message), so an empty chat already shows the
  fixed cost of system + tools.
- After each round the provider's `usage.prompt_tokens` (already captured in
  `transport.complete`, stored on `AssistantStep`) replaces the estimate and the
  report says `measured`.
- The Hub deletes its copies (`chat_prompt.estimate_tokens`,
  `_history_messages` trimming, `AssistantDestination.history_budget` body) and
  calls `scitex_genai.conversation` (new dependency, pinned).

**Wire.** A new SSE event before the first chunk (and refreshed after tool
rounds): `{"type": "context", "used", "window", "percent", "estimated",
"dropped_turns", "compacted", "quota"}`. `quota` is filled only when known:
provider rate-limit headers (`x-ratelimit-remaining-tokens` / `-requests`,
captured in `transport.py`), the user's `LLMConnection` daily limits, and the
funded-chat allowance (`chat_allowance.py`); otherwise `null` — never guessed.

### D4a — Cache-friendly request order (performance)

Changing the tool or context set on every page switch invalidates the
provider's prompt cache. Each request is therefore built in a fixed order,
from most stable to least stable:

1. **Stable prefix**: the identity line, `ACTION_RULES`, and the always-on
   primitives (the Hub baseline tools), in a deterministic order (sorted by
   operation id) with byte-identical text.
2. **Per-chat**: the user's selected context (D3). It changes only when the
   user changes the selection.
3. **Per-page tail**: the page's app, its `uses` apps, their tools and page
   hints, then the history and the new message.

On navigation only the tail changes. Tool schemas are emitted in the same
order every time, so the shared prefix stays cacheable (for providers that
cache by prefix: Anthropic `cache_control` breakpoints after (1) and (2),
OpenAI-compatible automatic prefix caching). D4's `ContextReport` also carries
`cached_prompt_tokens` when the provider reports it, and `AssistantStep`
stores it, so the **cache hit rate** can be measured per page switch (target:
the prefix hits on ≥80% of rounds after the first).

**Built 2026-12-24** (`assistant/tool_search.py`): a large AI is sent one short list of
tools that does not depend on the page or the message, and finds every other tool with
`find_tools`. (1) and the tools of (2) and (3) are therefore the same bytes for the whole
conversation. What the provider
read from its cache is kept per round (`AssistantStep.cached_tokens`) and summed in
`hub.assistant-months.get`; a provider that does not say leaves it empty (vLLM says it only
with `--enable-prompt-tokens-details`).

### D5 — UI (req. 2, 3)

- **Meter** in the pane header beside `model-badge.ts`: a thin bar + "34% of
  128k" (or "4.1k tokens · window unknown"); amber ≥70%, red ≥90%; hover shows
  the system / tools / history / message split and quota. New
  `context-meter.ts`.
- **Trim notice**: when `dropped_turns > 0` the transcript shows one inline,
  non-blocking note "Older N messages are no longer sent to the model"
  (`compacted` → "summarised"). Shown once per change, not per turn.
- **Context picker** in the Config tab (`config-mode.ts`, new
  `config-context.ts`): per app, checkboxes for operations, skills and context
  items with a **Select all** box, and a scope switch **This chat / Default for
  all chats**; a "this chat overrides your defaults — reset" chip when an
  override exists. Items unavailable for permission reasons are shown disabled
  with the D2 reason.
- All strings through Django i18n / the existing `locale/ja` catalogue.

### D6 — Running the agent in SAC (req. 4; Rule 1: where it runs)

| | **A. In-process loop (today)** | **B. SAC-backed agent** |
|---|---|---|
| Latency | lowest; no cold start | container start / resume; `POST /v1/turn` hop |
| Tools | the D1 toolset as OpenAI tools | hosted MCP (`/api/v1/mcp/auth`) + real skills, bash, files |
| Long tasks | bounded by `MAX_STEPS`, 600 s turn | hours; independent context window |
| Isolation | Django worker, REST views as the user | Apptainer sandbox per agent |
| Cost / capacity | per-request | a resident process (or pool) per active user |
| Security | user session; CSRF | a per-user, **toolset-scoped** OAuth token (#1606); must never hold a broader key |
| Accounting | `AssistantStep` + D4 | agent's own session quota; must be mapped back to D4 |

**Decision:** keep **A** as the default and design D1–D4 so **B** consumes the
*same* toolset: the resolver's output is also expressible as a scope set on a
short-lived hosted-MCP token, so a SAC agent sees exactly what the pane would
offer, with the same permission checks (REST stays authoritative). B ships as a
staff-only pilot behind `SCITEX_HUB_ASSISTANT_BACKEND=sac` once D1/D2 exist;
broad rollout is a later decision based on cold-start latency and per-user
capacity measured in the pilot.

## Migration

- Additive schema only (two new tables); no data migration. Users without
  preferences get the manifest defaults, so behaviour is unchanged until they
  choose.
- `SCITEX_HUB_CHAT_PROJECT_API_PACKAGES`, `SCITEX_HUB_ASSISTANT_ACTION_MODULES`
  keep working during the transition; deprecation warnings once manifests cover
  the same apps; removal in a later PR.
- `services/project_api_tools.py` is replaced by the resolver (its caller
  `llm_service.py` moves to `resolve_toolset`).
- The Hub's budget code is removed only after the scitex-genai release with
  `account()` is pinned; the #1635 tests keep passing against the delegated
  implementation.
- Deployments that rely on `tools: false` destinations keep them; the pane now
  says why tools are unavailable instead of failing quietly.

## Risks

- **Tool-count growth** (baseline + manifest) costs tokens on every round and
  hits per-minute provider limits (Groq). Mitigation: tools are counted in D4,
  manifests stay small, user selection narrows, descriptions stay `brief()`ed.
- **Prompt-cache misses on navigation.** Page switches change the toolset,
  which breaks the cache and costs latency and tokens on every round.
  Mitigation: D4a ordering (stable prefix first, page tail last, deterministic
  tool order) and a measured cache hit rate (`cached_prompt_tokens` on
  `AssistantStep`). A regression test asserts that the prefix is
  byte-identical across two pages.
- **Step-by-step imitation of the UI** wastes rounds and steps. Mitigation:
  the system rules tell the model to take the shortest path (the one-call
  operation when it exists), and `operation_starters` already put the task
  verb first.
- **Pre-filter drift** from the REST view's real checks. Mitigation: REST
  remains authoritative; a test asserts every offered operation is callable by
  that user, and every hidden one 403s.
- **Wider reach, more consequence.** Newly reachable writes (Hub dock) go
  through the existing confirm verbs; the baseline is read-only.
- **Estimates are approximate** (no shared tokenizer). Mitigation: measured
  `prompt_tokens` replace them after the first round; the UI says "estimated".
- **Prompt injection via tool results** into a wider toolset. Mitigation:
  unchanged result compaction, confirm gate, no tool can widen its own toolset.
- **SAC multi-tenancy** (token scope, project confinement, resident cost) —
  contained to a staff-only pilot.
- **Stale preferences** after manifest changes — unknown ids ignored.

## PR plan (ordered; each small, with its own tests)

1. **scitex-hub — Pane resolves projects like the rest of the Hub, and says why
   a tool is missing.** `resolve_project` → `find_accessible_project`; add the
   read-only Hub dock baseline (`admitted_plugins([HUB_REF])`); app operations
   add to, not replace, other actions; `Unavailable` reasons in the system
   prompt and log. Tests: `tests/apps/llm_app/test_assistant_toolset.py`
   (collaborator project, `owner~slug` / `prj_…` refs, Hub dock offered,
   reason codes).
2. **scitex-sdk — `assistant` block in the app manifest.** Schema, validator
   rule, `assistant_capabilities(manifest, plugins)` helper (patterns →
   operation ids, skills, context items). Tests in scitex-sdk
   `tests/app/test_manifest_assistant.py`.
3. **scitex-hub — Toolset resolver over the manifest, with permission
   pre-filter.** `assistant/toolset.py`; scope/tier/project checks; retire
   `services/project_api_tools.py`; `hub.assistant-toolsets.get`. Tests:
   offered ⇒ callable, hidden ⇒ 403; hosted-MCP parity; `uses` apps offered; stable-prefix order (D4a: prompt prefix byte-identical across two pages).
4. **scitex-genai — `conversation.account()` context report.** Per-part
   counts, window %, dropped turns, measured override. Tests in
   `tests/scitex_genai/conversation/test__account.py`.
5. **scitex-hub — Context meter and trim notice.** Depend on scitex-genai;
   delete duplicated budget code; `context` SSE event; `cached_prompt_tokens` on `AssistantStep` (cache hit rate); quota from rate-limit
   headers / daily limits; `context-meter.ts`. Tests: Python event tests,
   `tests/ts/shared/components/global-ai-chat-context-meter.test.ts`,
   Playwright screenshot.
6. **scitex-hub — Context preferences (models, API, precedence).** Two tables +
   migration, endpoints, precedence in the resolver. Tests: precedence matrix
   (chat > global > manifest default), select-all includes later items,
   selection never widens.
7. **scitex-hub — Context picker in the Config tab.** `config-context.ts`,
   This chat / Default switch, reset chip, disabled-with-reason items, i18n.
   Tests: TS unit tests + Playwright screenshot.
8. **scitex-agent-container + scitex-hub — SAC backend pilot (staff-only).**
   Toolset-scoped short-lived hosted-MCP token; dispatch via `POST /v1/turn`;
   map agent events to pane SSE and usage to D4. Tests: token-scope test
   (cannot call outside toolset), event-mapping tests; SAC-side contract doc.
