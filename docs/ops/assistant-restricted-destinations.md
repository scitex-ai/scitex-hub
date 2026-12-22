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

* Only `true` and `false` are accepted. **One mistake closes the whole list**:
  if the list is not valid JSON, or any entry has an unknown key or an invalid
  value, no AI is offered to anybody, the default destination included. The
  pane says that an administrator has to correct the list, the log names the
  entry and the key (ERROR), and `manage.py check` fails with `llm_app.E003`.
  Run it before restarting.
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

The limit survives deleting the account. A keyed hash of the account's e-mail
addresses is kept as long as a turn record; an account created with one of
them, or given one later, is limited at once. Untick the rule, or delete it,
to lift the limit. Somebody who signs up with another address is not
recognised: a destination with `requires_approval` stays closed to them, an
open one does not.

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
3. To stop access, run **Revoke**. The approval is read before every request to
   the AI, also within a turn that is running: only the answer already being
   written is finished. To change an approved row, revoke it, edit it and
   approve it again.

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

* Something with the exact shape of a secret (a private key that parses, a
  token with a provider's prefix, 8 to 64 ASCII letters and digits after
  `password=`) is replaced by `[masked 40 characters]`, so its place and length
  stay visible, and **Masked** is ticked. At most three per text: a text with
  more is stored as it was written. The original is not kept.
* An attached image is stored once, as sent, under its SHA-256; the messages
  refer to it.
* Of the tools offered, only the names are kept. When the provider asks to
  wait, the same messages may be sent again; they are recorded once. When the
  model wrote a tool call that cannot be read, the request is repeated once with
  a note to it: `repeats` in that request holds the note.

### Finding a person's records

Django admin, **Assistant turn records**: search by username, user id,
destination or model, and filter by date. Open a row to read it, or select rows
and run **Export** (JSON Lines, images included). A person's username is stored
as it was at the time, so search by user id after a rename.

Permissions: **Can view assistant turn record** and **Can export assistant turn
records**. Nobody can edit or delete a record in the admin.

**Assistant record accesses** lists who read which record: reader (name and
number), time, viewed or exported, turn and person. It has its own **Can view**
permission, cannot be changed in the admin and stays when the reader's account
is deleted. A record may show texts of earlier turns; those turns are logged as
**shown with another record**. Opening the list of records is not logged: it
shows no content and cannot be filtered by content.

### How long records stay

One year from each turn's own start (operator's decision, 2026-12-22). The
daily task `assistant-turn-records-retention-purge` (04:45 JST) then deletes
them; if it fails it logs an ERROR and the next run catches up. An expired
record cannot be listed, opened or exported in the admin, purged or not. The
period is `SCITEX_HUB_ASSISTANT_TURN_RECORD_RETENTION_DAYS` (`1` to `365`,
default `365`: it can only be shortened); the notice in the pane and the
account deletion pages use it.

Earlier messages of a conversation are sent again with every question. Such an
AI only gets the ones that are still on record for the same person: a message
whose turn was deleted, one from another AI and one the client changed are left
out, and the pane says so. A record stores an earlier message as a reference
(turn id and SHA-256) to the turn that holds it, so its text is deleted with that
turn; after that the later record shows `[deleted with turn <id>]`. The admin
page and an export show the text a reference stands for. The `texts` of a record
are the forms of its question and answer that later turns may refer to; they
matter when the pane showed something else than it sent. The model's own new
answer is its turn's text, even when it repeats something older.

The same purge covers the Hub's other copies of the turn:

| Copy | What happens |
|---|---|
| Step log (`AssistantStep`) | Arguments and results are erased; time, tokens and tool name stay for the usage totals. |
| The person's conversation (`ChatMessage`), also when shared | The messages are deleted, an empty conversation too, and a title made from them is reset. After the period nobody is shown them, even when the purge is late. |
| The browser's own copy | Dropped when the pane next opens after the period. |

The server marks a saved message: by the turn it named in its answer
(`X-SciTeX-Turn`), else because the text is one of the person's recorded turns,
else because the conversation already holds a recorded message. In a
conversation that used such an AI, later messages with another AI are therefore
deleted after the period too.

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
approved the use and when; the admin log and the access log keep only the
account's number.
