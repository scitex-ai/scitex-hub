# ADR 0003: No rollback Compose file is kept in the repository

- **Status:** Accepted
- **Date:** 2026-06-07
- **Related:** ADR-0001 (rename from `scitex-cloud` to `scitex-hub`)

## Context

When the production containers were moved to the new project name, a second
Compose file described the old ones, so that they could be started again. The
question was whether to keep such a file in the repository.

## Decision

No. The file was used once. A file for going back is made for each change, from
the definition that runs at that moment.

## Reasons

1. It described one state: old project, image and volume names. For any later
   change it would be wrong.
2. The expected answer to a bad change is a corrected release, not an old stack.
3. A file that looks usable but is not tested against the running system is
   worse than none.

## Consequences

- The repository describes only what runs now.
- A change of production needs its own way back, written and rehearsed before the
  change (`docs/runbooks/prod-change-rehearsal.md`).

## Rules that came out of the move

- Pass the settings file to Compose explicitly (`--env-file`), with an absolute
  path. The `env_file:` of a service does not fill `${NAME}` in the file itself.
- Move a database with a dump, not by copying its volume, and compare row counts.
- Restore a dump before Django starts. Django would create the same tables first.
- A volume marked `external` must exist before `up`.
- Never manage a host only through a service that the change stops.
