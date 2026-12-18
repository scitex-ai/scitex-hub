# Production per-project Clew store

**Status:** decided 2026-12-04 (card `hub-prod-editor-compile-claim-store-20261203`)

## Problem

On prod, the editor's full compile failed for every manuscript with
registered claims. scitex-writer renders `\vclaim` values from scitex-clew,
and the Hub hands writer the project's store through
`scitex_sdk.host.store_access(request, project_id)`, which `HubProjectStore`
implements. Prod had **no store behind that seam**:

- no `SCITEX_HUB_STORE_PROVISIONER_DSN`;
- no hand-configured tenants;
- no store database: prod Postgres held only the app, NAS and analytics
  databases.

Dev had a store, but it was defined only in a private override outside this
repository. `deployment/docker/docker_dev/docker-compose.yml` now has the
same `clew_store` service: same profile, same keys (in `envs/.env.dev`), and
the same bootstrap script, mounted from `docker_prod/clew-store/`
(`tests/config/test_dev_compose_clew_store.py`). The dev rollout is the prod
one below with `docker compose` in `docker_dev/` and `envs/.env.dev`.

Account deletion removes the owner's tenant (`deprovision_tenant`). The
namespace belongs to the owner role and the provisioner is only a NOINHERIT
member of it, so the namespace is dropped after `SET LOCAL ROLE` to the
namespace's owner, the same way provisioning fills it; the login is then
dropped as the provisioner, which created it.

## Decision

The per-project store is part of the prod deployment and is defined in
`deployment/docker/docker_prod/docker-compose.yml`:

| What | Why |
|---|---|
| A dedicated `clew_store` PostgreSQL service with its own `clew_store_data` volume, never the app database. | Tenant data, roles and RLS policies are isolated from the app schema, its pooler and its backups. A provisioner with `CREATEROLE` never touches the app database. |
| One tenant per project **owner**: a random UUID, an unprivileged LOGIN, and a private namespace. All tables use FORCE ROW LEVEL SECURITY on `SESSION_USER`. | `scitex_dev.store.provision_tenant_store`. A tenant can read and write only its own rows, even through a shared pool. |
| One **scope** per project, equal to the project's `.scitex/clew/project-id`. | Runs inside the project and Hub reads meet on the same scope (`scitex_clew.tenant.project_scope_for`). |
| A hardened database: `REVOKE ALL ON DATABASE ... FROM PUBLIC`, `REVOKE ALL ON SCHEMA public FROM PUBLIC`. | A login that was not explicitly granted CONNECT is refused before RLS is ever consulted. |
| A provisioner login with exactly what provisioning needs: `CREATEROLE`, `CONNECT ... WITH GRANT OPTION`, `CREATE` on the database, and NOINHERIT membership in the owner role. It also has `NOSUPERUSER NOCREATEDB NOREPLICATION NOBYPASSRLS`. | It creates tenant logins, grants them CONNECT, creates schemas owned by the owner role, and `SET ROLE`s to the owner only inside provisioning transactions. |
| A NOLOGIN, NOBYPASSRLS owner role (`SCITEX_HUB_STORE_OWNER_ROLE`). | `provision_tenant_store` refuses anything else. Nobody logs in as the owner. |
| An idempotent bootstrap (`clew-store/bootstrap.sh`). It runs on the volume's first initialisation and can be re-run with `scripts/deploy/compose.sh prod exec clew_store clew-store-bootstrap`. | Rotating a password or re-applying grants is one command. Credentials come from the container environment (`\getenv`), never from argv. |
| The service is opt-in through `COMPOSE_PROFILES=clew-store` until the host has its secrets. | Compose interpolates the whole file, so `:?` guards would block every prod deploy on hosts that have not rolled this out. With the profile, the store simply is not started there. |

When the store is not configured, the system **fails closed**:

- `HubProjectStore.store_access` raises `CapabilityUnavailable("Clew records
  are not configured for this project yet")`;
- the Clew app answers 503;
- writer's editor compile refuses a manuscript with registered claims with a
  message saying that no claim store is configured for this project on this
  server.

Writer never falls back to the process environment's store in hub mode
(scitex-writer `test_compile_hub_no_env_fallback.py`).

## MCP tools (`/mcp`, `/api/v1/tools/`)

The umbrella MCP server runs inside the Hub process. Its writer claim, compile
and export tools and its clew tools run against **the caller's project store**
(`apps/infra/mcp_api/store_bound.py`), never the process environment's store.
That environment store belongs to the deployment; on dev it is the shared cards
store.

- **The caller** is the REST user, or the bearer API key's user on `/mcp`.
- **The project** comes from the `X-SciTeX-Project: owner/slug` header. A
  project the caller cannot open and one that does not exist get the same
  "Project not found." refusal.
- **The store** is `scitex_sdk.host.store_access` for that user and project.
  It is passed through writer's `claims_store_scope` and clew's
  `project_store`.
- **With no store**, writer returns its no-store refusal, and clew tools are
  refused with the same text.
- **Path arguments** are confined to the project directory.
- **`clew_rerun_*`** stays refused: it would execute recorded scripts inside
  the Hub process.

## Environment keys (names only; values are generated on the host)

| Key | Used by |
|---|---|
| `COMPOSE_PROFILES=clew-store` | compose: starts `clew_store` |
| `SCITEX_HUB_CLEW_STORE_DB` (default `scitex_clew_store`) | `clew_store`, bootstrap |
| `SCITEX_HUB_CLEW_STORE_SUPERUSER` (default `clew_store_admin`) | `clew_store` image, bootstrap only |
| `SCITEX_HUB_CLEW_STORE_SUPERUSER_PASSWORD` | `clew_store` image, bootstrap only |
| `SCITEX_HUB_STORE_OWNER_ROLE` (default `scitex_cloud_owner`) | bootstrap, Hub |
| `SCITEX_HUB_STORE_PROVISIONER_ROLE` (default `scitex_hub_store_provisioner`) | bootstrap |
| `SCITEX_HUB_STORE_PROVISIONER_PASSWORD` | bootstrap |
| `SCITEX_HUB_STORE_PROVISIONER_DSN` = `postgresql://<provisioner role>:<password>@clew_store:5432/<store db>` | Hub (django) |
| `SCITEX_HUB_STORE_TENANT_SECRETS` (optional JSON) | Hub: hand-configured tenants win |

`clew_store` receives only its own keys (no `env_file`). django reads the
provisioner DSN from `envs/.env.prod`, as it reads every other key.

## Rollout (prod; operator)

1. Deploy a Hub image with scitex-writer >= 2.49.8 and scitex-clew >= 0.42.2.
2. On the host, generate three secrets:
   `python -c 'import secrets; print(secrets.token_urlsafe(32))'`.
   Write the keys above into `deployment/docker/envs/.env.prod`, including
   `COMPOSE_PROFILES=clew-store` and the provisioner DSN built from the same
   role and password. Do not commit them.
3. `scripts/deploy/compose.sh prod up -d clew_store`. Wait for it to become
   healthy; the bootstrap runs on first init, and its log ends with
   "clew-store bootstrap: ... in place".
4. Recreate django so it reads the provisioner DSN:
   `scripts/deploy/compose.sh prod up -d --force-recreate django`.
5. Optional: provision existing projects ahead of their first request with
   `manage.py provision_project_stores --all`. It prints outcomes only.
6. Verify:
   - open a project with claims in the editor and compile;
   - `claims_rendered.tex` is regenerated and the compile result is not
     `claims_store_unavailable`;
   - in the Clew app, the project's stats answer 200, not 503.

Rollback: unset `SCITEX_HUB_STORE_PROVISIONER_DSN` and recreate django.
Projects then return to the fail-closed refusal. The `clew_store_data` volume
keeps the tenants' records.

## Schema upgrades (every deploy; automatic)

A Clew release can declare a new store field (0.55 added
`claims_rows.source_references`). Tenant logins may not run DDL, so with
scitex-dev >= 0.72 a store that lacks a declared column refuses to open
(`StoreSchemaOutdatedError`) until its owner adds it. Every entrypoint (dev
and prod, web and worker roles) therefore runs
`manage.py migrate_tenant_stores` after `manage.py migrate` and before the
server starts. It is the hub's form of

    scitex-dev store migrate --dsn "$SCITEX_HUB_STORE_PROVISIONER_DSN" \
      --schema scitex_clew.tenant:tenant_schemas \
      --owner-role "$SCITEX_HUB_STORE_OWNER_ROLE" --all-namespaces

- It prints one line per store: `current`, `migrated ... added ...` or
  `FAILED ...`. Stores that are already current are not touched.
- Any failed store exits 1. Under the entrypoint's `set -e` that stops the
  boot, so the container never serves on stores it could not migrate.
- `--dry-run` reports what each store lacks and changes nothing.
- With no provisioner DSN (local runs, CI) it reports that and exits 0.
- `make migrate` in `docker_dev/` and `docker_prod/` runs it too.

## Tests

- `tests/security/test_tenant_store_migration.py` (disposable cluster) ages
  two provisioned tenants (drops `claims_rows.source_references`) and runs
  `migrate_tenant_stores` as a NOINHERIT provisioner that may only SET ROLE to
  the owner. Every tenant gets the column, current stores are left alone,
  `--dry-run` changes nothing, and a wrong owner role fails.
- `tests/apps/project_app/test_migrate_tenant_stores_command.py` (CI): no
  provisioner is a no-op; an unreachable store database exits non-zero and
  does not echo the DSN.
- `tests/config/test_entrypoints_migrate_tenant_stores.py` (CI): all four
  entrypoints call it unguarded between `run_migrations` and `exec "$@"`, and
  a failing step stops the shipped `django.src` under `set -e`.
- `tests/config/test_prod_compose_clew_store.py` (CI) pins the service shape:
  - a separate service and volume;
  - no published port;
  - no `env_file`;
  - the profile;
  - the bootstrap mounts and grants.
- `tests/security/test_clew_store_provisioning.py` runs on a disposable
  cluster (`SCITEX_CLEW_TEST_ADMIN_DSN`). It covers:
  - `BootstrapScriptProvisioningTest`: the first request of an unconfigured
    owner, provisioned with roles that **this bootstrap script** created;
  - `UnconfiguredStoreAccessTest`: the clear `CapabilityUnavailable`.
