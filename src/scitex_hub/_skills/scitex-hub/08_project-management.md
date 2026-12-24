---
description: |
  [TOPIC] Project Management CLI
  [DETAILS] CLI, Python and MCP project CRUD over the Hub's v1 API (/api/v1/hub/projects) — list, get, create, update, delete. Authenticates with an API key; default server https://scitex.ai.
tags: [scitex-hub-project-management]
---

# Project Management CLI

Every command calls the Hub's v1 API (`/api/v1/hub/projects`) with an API key
(`Authorization: Bearer`). The key comes from `$SCITEX_HUB_TOKEN`, the token
cached by `scitex-hub auth login`, or `$SCITEX_API_KEY`; create one at
https://scitex.ai/accounts/settings/api-keys/. Without a key the server answers
`HTTP 401 api.unauthenticated` and the CLI prints that message.

The server is `https://scitex.ai` unless `--url`, `$SCITEX_HUB_URL` or the
config key `hub.url` says otherwise (the same rule for every command).

## Commands

```bash
scitex-hub project list [-q NAME] [--limit N] [--json]
scitex-hub project get <project> [--json]
scitex-hub project create <name> [-d "description"] [--visibility private|public] [--json]
scitex-hub project update <project> [-d "description"] [--visibility private|public]
scitex-hub project delete <project> [--yes]
scitex-hub project --url https://scitex.ai list      # any server
```

Making a project public or private, creating a public one, and setting a grade need a key with
full rights ("Everything"); any other key gets 403 `hub.full_rights_needed`. The site can do it too.

`<project>` is `owner/slug`, a bare slug of your own project, or `prj_<uid>`.
Writes (`create`, `update`, `delete`) take `--dry-run` and `--yes`, and send an
`Idempotency-Key`. `list` follows the cursor pages to the end.

A project created through the API starts empty (templates are chosen on the web
page). Renaming is not in the API yet: `project rename` prints the Settings page
to rename it on.

## Python API

```python
from scitex_hub.project import (
    project_list, project_get, project_create, project_update, project_delete,
)

projects = project_list()                  # [{"id": "alice~eeg", "handle": "alice/eeg", "uid": "prj_...", ...}]
p = project_create("my-research", description="Paper on X")
project_update("my-research", visibility="public")
project_delete("my-research")              # confirms with the handle; owner only
```

Errors raise `scitex_hub._v1.HubApiError` (a `RuntimeError`) with the server's
`status`, `code`, `detail` and `link`.

## MCP Tools

| Tool | What it does |
|------|-------------|
| `project_list` | List your projects |
| `project_get` | One project |
| `project_create` | Create a project (empty) |
| `project_update` | Change description / visibility |
| `project_delete` | Delete a project you own |
| `project_switch` | Switch the active project (on-site only) |

## Calling the v1 API directly

Where the parameters go depends on the method:

- **GET** reads them from the query string:
  `GET /api/v1/hub/files?project=alice/eeg&recursive=true`
- **POST, PATCH, PUT, DELETE** read them only from the JSON body, `project`
  included. A `?project=` in the URL of a write is ignored, and the call fails
  with `400 api.missing_parameter` ("missing required parameter(s): project").
  Writes also need an `Idempotency-Key` header.

```bash
curl -X POST "https://scitex.ai/api/v1/hub/files/README.md/move" \
  -H "Authorization: Bearer $SCITEX_HUB_TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"project": "alice/eeg", "to_path": "docs/README.md"}'
```

A file in the URL is its path with `/` written as `~` (`docs~README.md`).

## Examples

```bash
export SCITEX_HUB_TOKEN="<your API key>"   # from /accounts/settings/api-keys/
scitex-hub project create neural-dynamics -d "Spiking network paper" --yes
scitex-hub project list
scitex-hub project delete neural-dynamics --yes
```

# EOF
