-- Read-only role for scripts/maintenance/umami_digest.py. NOT applied automatically.
-- Run as a superuser, connected to the `umami` DB, with psql variable :pw set (hex):
--   psql -v pw="$(openssl rand -hex 24)" -d umami -f umami-digest-readonly-role.sql
-- Store the password only in the operator's credential store / ~/.pgpass (mode 600).
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL password_encryption = 'scram-sha-256';
CREATE ROLE umami_digest LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
  NOINHERIT CONNECTION LIMIT 2 PASSWORD :'pw';
ALTER ROLE umami_digest SET default_transaction_read_only = on;
ALTER ROLE umami_digest SET statement_timeout = '60s';
GRANT CONNECT ON DATABASE umami TO umami_digest;
GRANT USAGE ON SCHEMA public TO umami_digest;
-- Only what the digest reads: events and sessions (country/device). No users, no websites' share ids.
GRANT SELECT ON public.website_event, public.session TO umami_digest;
COMMIT;
\echo ROLE_SETUP=DONE
