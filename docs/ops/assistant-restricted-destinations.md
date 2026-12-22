# Restricted AI destinations: approval and turn records

For an AI in the assistant pane that only confirmed people may use, and whose
use must be on record (TSUBAME). Two independent flags on the destination's
entry in `SCITEX_HUB_ASSISTANT_DESTINATIONS`; both are off by default.

```json
{"label": "Qwen · TSUBAME", "provider": "TSUBAME", "model": "qwen3",
 "api_base": "https://inference.example/v1",
 "api_key_env": "SCITEX_HUB_TSUBAME_API_KEY", "tools": true,
 "requires_approval": true, "record_turns": true}
```

* Only `true` and `false` are accepted. Anything else leaves the entry out.
* Changing the list needs a restart, like every setting. Approvals do not.
* `"staff_only"` still applies: an outside person must also be able to pass it,
  so remove it from an entry meant for them.
* Entries with the same `api_base` and `model` share both flags, including the
  default destination (`SCITEX_APP_LLM_*`). The same server under another
  address, or another model on it, is a separate entry and needs its own flags.

## Accounts of outside people

Before anything else, limit the account to its approved AI: Django admin,
**Assistant account rules**, **Add**, choose the person, leave **Only approved
destinations** ticked. The same permission as approving is needed.

Such an account can use no destination without a valid approval, whatever the
entry says, so a model added later is closed to it by default. This also closes
its own provider key (chat, app builder, terminal), the SciTeX-funded messages
and Writer's AI. With no valid approval it has no AI at all, and is told so. The
rule is read on every request, and if it cannot be read the request is refused.

Without this rule a person could switch models in the middle of a conversation,
and the earlier messages would go to the new model.

It cannot reach what the person runs in their own workspace: a terminal,
notebook or job there has internet access, and no key of the Hub.

## Approving a person (`requires_approval`)

Without a valid approval nobody sees the destination or can send to it. This
includes new accounts, staff and superusers.

1. Django admin, **Assistant destination approvals**, **Add**: choose the
   person and the destination, tick what the signed paper form confirms
   (Japanese nationality, residence in Japan, not 特定類型), and set an end
   date if there is one. Do not enter anything else from the form.
2. In the list, select the row and run **Approve**. It is refused until all
   three points are ticked. The reviewer and time are stamped.
3. To stop access, run **Revoke**. It applies from the person's next request;
   an answer already being written is finished. To change an approved row,
   revoke it, edit it and approve it again.

An approval belongs to one provider name, model and address. If any of these
changes, everybody needs a new approval.

Permissions: `add` / `change` / `view` on the approvals to prepare them, and
**Can approve and revoke the use of an AI destination** to decide.

## Turn records (`record_turns`)

Every turn is one row, written by the server: person, project, model, each
request's messages, each reply, every tool call with its whole result, the
status, and start and end times. It is created before anything is sent. If it
cannot be written, the turn stops and nothing more is sent. The pane says that
the AI records the conversation; a page that has not shown this is refused.

| Status | Meaning |
|---|---|
| `completed` | The answer was given. |
| `failed` | The model or the Hub failed; `error` says how. |
| `interrupted` | The person left. A reply that came later is in the last request. |
| `started` | Still running, or the server process was stopped during the turn. |

What differs from what was sent:

* Secrets (keys, passwords, tokens) are replaced by `[Filtered]` and home
  folders by `~`. **Masked** is then ticked. The original is not kept.
* An attached image is stored once, as sent, under its SHA-256; the messages
  refer to it.
* Of the tools offered, only the names are kept. When the provider asks to
  wait, the same messages may be sent again; they are recorded once.

### Finding a person's records

Django admin, **Assistant turn records**: search by username, user id,
destination or model, and filter by date. Open a row to read it, or select rows
and run **Export** (JSON Lines, images included). A person's username is stored
as it was at the time, so search by user id after a rename.

Permissions: **Can view assistant turn record** and **Can export assistant turn
records**. Nobody can edit or delete a record in the admin. Every opened or
exported record leaves a Django admin log entry with the reader's name; it is
shown under the record's **History**.

### How long records stay

One year from each turn's own start (operator's decision, 2026-12-22). The
daily task `assistant-turn-records-retention-purge` (04:45 JST) then deletes
them; if it fails it logs an ERROR and the next run catches up. An expired
record cannot be listed, opened or exported in the admin, purged or not. The
period is `SCITEX_HUB_ASSISTANT_TURN_RECORD_RETENTION_DAYS` (default `365`, at
least 1); the notice in the pane and the account deletion pages use it.

Earlier messages of a conversation are sent again with every question. A record
stores such a message as a reference (turn id and SHA-256) to the turn that
already holds it, so its text is deleted with that turn; after that the later
record shows `[deleted with turn <id>]`. The admin page shows the text a
reference stands for; an export contains the references, so export the earlier
turns too. A message that matches nothing on record (it came from another AI, or
was changed) is stored whole, marked `"history": "unmatched"`, and stays with
that turn. The model's own new answer is its turn's text, even when it repeats
something older.

The same purge covers the Hub's other copies of the turn:

| Copy | What happens |
|---|---|
| Step log (`AssistantStep`) | Arguments and results are erased; time, tokens and tool name stay for the usage totals. |
| The person's conversation (`ChatMessage`), also when shared | The messages are deleted, an empty conversation too, and a title made from them is reset. |

Not covered by it:

* **Database backups.** `scripts/deployment/backup_database.sh` removes backups
  older than 7 days, and only when it runs. A deleted record can be in a backup
  until then.
* **Exports.** Whoever exports records must delete the file in time.
* **Files the AI saved in the project** belong to the person.
* The error store (deleted after 90 days) and the log files (rotated by size)
  get no prompts or replies. Of a provider's error the log has only the status,
  the code and the length; its words are on the turn's record.
* The cache of repeated API calls holds the result of an app operation the AI
  ran, never the prompt or the reply, for 24 hours.

Deleting a conversation, a project or the account does not delete a record. The
account deletion pages tell a person who has records that they stay, and for how
long. The approval row is deleted with the account. Each record keeps who
approved the use and when, and the admin log keeps only the account's number.
