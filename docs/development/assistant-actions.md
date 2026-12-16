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
* An entry that does not validate (scheme, host, credentials in the URL, a
  key variable outside `SCITEX_*API_KEY`) is left out and logged.
* `GET /apps/llm/api/model/` returns `destinations` (id, label, provider,
  model, api_base, tools). The browser sends the chosen `destination_id`; the
  server refuses an id it does not list (409). Nothing else changes for
  metering: requests are made exactly as before, per destination.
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
* **Projects are the user's own.** `ctx.project` is resolved from the pane's
  project, owner-only; an action that needs one is not offered without it.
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

## 3. Where the code is

* `apps/infra/llm_app/assistant/destinations.py` - the list of destinations.
* `apps/infra/llm_app/assistant/transport.py` - the chat-completions client.
* `apps/infra/llm_app/assistant/actions.py` - the action registry and helpers.
* `apps/infra/llm_app/assistant/turn.py` - one turn: tools, then text.
* `templates/chat/partials/assistant_status.html`,
  `static/shared/ts/components/_global-ai-chat/model-badge.ts` - the switcher.
