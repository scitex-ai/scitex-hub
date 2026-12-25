-- Read-only role for scripts/maintenance/umami_digest.py. NOT applied automatically.
--
-- Run once as the cluster superuser, connected to the `umami` DB:
--   docker exec -i scitex-hub-prod-postgres-1 psql -X -v ON_ERROR_STOP=1 \
--     -U <superuser> -d umami < umami-digest-readonly-role.sql
--
-- No password: the role can log in only where pg_hba.conf trusts the local
-- socket inside the Postgres container, which the digest reaches through the
-- forced-command SSH key (umami-digest-ssh-gate.sh). Network logins use
-- scram-sha-256 and always fail for a role without a password, so there is no
-- secret to generate, store, release or rotate.
--
-- Least privilege: CONNECT on `umami`, USAGE on schema public, SELECT on the two
-- tables the digest reads (website_event, session). Nothing else is granted.
-- (PostgreSQL 15+: PUBLIC has no CREATE on schema public; checked below.)
\set ON_ERROR_STOP on
BEGIN;
CREATE ROLE umami_digest LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
  NOBYPASSRLS NOINHERIT CONNECTION LIMIT 2 PASSWORD NULL;
ALTER ROLE umami_digest SET default_transaction_read_only = on;
ALTER ROLE umami_digest SET statement_timeout = '60s';
ALTER ROLE umami_digest SET idle_in_transaction_session_timeout = '60s';
GRANT CONNECT ON DATABASE umami TO umami_digest;
GRANT USAGE ON SCHEMA public TO umami_digest;
GRANT SELECT ON public.website_event, public.session TO umami_digest;
COMMIT;

-- Verification (read-only): every line must print t.
SELECT has_table_privilege('umami_digest', 'public.website_event', 'SELECT') AS select_events,
       has_table_privilege('umami_digest', 'public.session', 'SELECT')       AS select_sessions,
       NOT has_table_privilege('umami_digest', 'public.website_event', 'INSERT,UPDATE,DELETE,TRUNCATE') AS no_event_writes,
       NOT has_schema_privilege('umami_digest', 'public', 'CREATE')         AS no_schema_create,
       (SELECT rolpassword IS NULL FROM pg_authid WHERE rolname = 'umami_digest') AS no_password,
       (SELECT count(*) = 2 FROM information_schema.role_table_grants
         WHERE grantee = 'umami_digest')                                   AS only_two_grants;
\echo ROLE_SETUP=DONE
