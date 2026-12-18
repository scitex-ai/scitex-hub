# Prod change runbook template (rehearsal → staging → GO → prod)

Copy this skeleton for any change to prod services, databases or credentials.
Keep secret values out of the runbook: record key names and sha256 prefixes only.

## 1. Rehearsal parity (before rehearsing)

A rehearsal only proves something if it runs under prod's settings.
Before writing the rehearsal, read these from prod (read-only) and copy them
into the throwaway environment:

- [ ] Postgres server version (`SELECT version()`). Use the same major image.
- [ ] `SHOW password_encryption`. A cluster still on `md5` stores md5 hashes
      for new or changed role passwords. A `scram-sha-256` rule in `pg_hba`
      then rejects them with `28P01`.
- [ ] `pg_hba.conf` rules: the auth method per connection type (local, host),
      and which ones use trust.
- [ ] The superuser name, and whether the container's `POSTGRES_USER` is a
      superuser (on staging it may not be).
- [ ] Every login role and the databases it uses
      (`SELECT rolname, rolsuper FROM pg_roles WHERE rolcanlogin`) on EVERY
      Postgres instance the change can touch.
- [ ] The schema and migration state of the affected database (schema only;
      never copy prod data into a rehearsal).
- [ ] The application image digest that runs now, and the target digest.
- [ ] The compose invocation (`scripts/deploy/compose.sh <env> ...`) and the
      options it accepts, e.g. whether the preflight models `--wait-timeout`.

## 2. Rehearsal

- Run in throwaway containers on a private network. Remove them afterwards.
- Cover: baseline → change → verify → rollback → verify again.
- Record timings. The time from stop to ready is the outage estimate.

## 3. Staging

- Check that staging is idle (recent logs, DB sessions, other in-flight
  releases) before touching it.
- Run the same script as for prod, with the same phases.

## 4. Gate

- Send "ready: <steps>, rollback, expected outage" and WAIT for an explicit GO.

## 5. Prod

- Backup first (database dump plus env file backup, with sha256 recorded).
- Start an outside monitor (a 1 s curl loop against the affected public
  endpoint and the main site) before the outage begins.
- Apply only the named service (`--no-deps --no-build --force-recreate`).

## 6. Verify and record

- Health, version, migrations, privilege checks, endpoint status codes, and
  the services that must stay unaffected.
- Outage seconds measured from outside.
- ISMS change-log row (no secret values), card update, merge the PR.
