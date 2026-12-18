#!/bin/sh
# -*- coding: utf-8 -*-
# File: deployment/docker/docker_prod/clew-store/bootstrap.sh
#
# Idempotent bootstrap of the production per-project Clew store database
# (the `clew_store` service). Safe to run any number of times.
#
# Runs automatically ONCE, on the volume's first initialisation (mounted into
# /docker-entrypoint-initdb.d/). Re-run it by hand after changing a role
# password or after upgrading the Hub:
#
#   scripts/deploy/compose.sh prod exec clew_store clew-store-bootstrap
#
# What it makes (see docs/deployment/clew-project-store.md for the decision):
#
#   * the store database ($POSTGRES_DB), hardened: PUBLIC can neither connect
#     nor create in schema public. Every tenant login is granted CONNECT
#     explicitly by the provisioner, one login at a time.
#   * the owner role ($SCITEX_HUB_STORE_OWNER_ROLE): NOLOGIN, NOBYPASSRLS. It
#     owns every tenant namespace; nobody logs in as it.
#   * the provisioner login ($SCITEX_HUB_STORE_PROVISIONER_ROLE), with exactly
#     what the Hub's provisioning (apps/infra/project_app/services/
#     project_store_provisioning.py) and scitex_dev.store.provision_tenant_store
#     need, and nothing more:
#       - CREATEROLE: create each owner's tenant LOGIN and set its search_path;
#       - CONNECT ON DATABASE WITH GRANT OPTION: grant CONNECT to each tenant
#         login on the hardened database;
#       - CREATE ON DATABASE: CREATE SCHEMA <tenant> AUTHORIZATION <owner>;
#       - membership in the owner role, NOINHERIT: it can create a schema owned
#         by the owner and SET ROLE to it inside a transaction, but holds none
#         of the owner's privileges by default;
#       - NOSUPERUSER NOCREATEDB NOREPLICATION NOBYPASSRLS.
#
# Credentials come from the container environment only (env_file), never from
# argv: psql reads them with \getenv, so they do not appear in `ps` or in
# `docker inspect` command lines.

set -eu

: "${POSTGRES_USER:?POSTGRES_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"
: "${SCITEX_HUB_STORE_OWNER_ROLE:?SCITEX_HUB_STORE_OWNER_ROLE is required}"
: "${SCITEX_HUB_STORE_PROVISIONER_ROLE:?SCITEX_HUB_STORE_PROVISIONER_ROLE is required}"
: "${SCITEX_HUB_STORE_PROVISIONER_PASSWORD:?SCITEX_HUB_STORE_PROVISIONER_PASSWORD is required}"

psql -v ON_ERROR_STOP=1 --no-psqlrc --quiet \
    --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv store_db POSTGRES_DB
\getenv owner_role SCITEX_HUB_STORE_OWNER_ROLE
\getenv provisioner_role SCITEX_HUB_STORE_PROVISIONER_ROLE
\getenv provisioner_password SCITEX_HUB_STORE_PROVISIONER_PASSWORD

-- Owner: NOLOGIN, NOBYPASSRLS (provision_tenant_store refuses anything else).
SELECT format('CREATE ROLE %I NOLOGIN', :'owner_role')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'owner_role')
\gexec
SELECT format(
    'ALTER ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',
    :'owner_role')
\gexec

-- Provisioner: the Hub's administration connection.
SELECT format('CREATE ROLE %I LOGIN', :'provisioner_role')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'provisioner_role')
\gexec
SELECT format(
    'ALTER ROLE %I LOGIN NOSUPERUSER NOCREATEDB CREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD %L',
    :'provisioner_role', :'provisioner_password')
\gexec
SELECT format('GRANT %I TO %I', :'owner_role', :'provisioner_role')
\gexec

-- Hardened store database.
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'store_db')
\gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I WITH GRANT OPTION',
              :'store_db', :'provisioner_role')
\gexec
SELECT format('GRANT CREATE ON DATABASE %I TO %I', :'store_db', :'provisioner_role')
\gexec
REVOKE ALL ON SCHEMA public FROM PUBLIC;
SQL

echo "clew-store bootstrap: database, owner role and provisioner role are in place"
