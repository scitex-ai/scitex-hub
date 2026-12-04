-- Umami least-privilege role. Run as a superuser, connected to the `postgres` DB,
-- with psql variable :pw set (hex). Idempotent-safe: fails if umami_app exists.
\set ON_ERROR_STOP on
BEGIN;
-- pg_hba requires scram-sha-256 for network logins; a cluster whose
-- password_encryption is still md5 would store a hash that can never log in
-- (measured on prod 2026-12-04: 28P01 for the new role until re-set as SCRAM).
SET LOCAL password_encryption = 'scram-sha-256';
CREATE ROLE umami_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
  CONNECTION LIMIT 30 PASSWORD :'pw';
ALTER DATABASE umami OWNER TO umami_app;
REVOKE ALL ON DATABASE umami FROM PUBLIC;
-- Other databases: keep every existing non-superuser login role able to connect
-- (explicit grant), then remove the implicit PUBLIC connect so umami_app has none.
DO $$
DECLARE d text; r text;
BEGIN
  FOR d IN SELECT datname FROM pg_database WHERE datname <> 'umami' AND datallowconn LOOP
    FOR r IN SELECT rolname FROM pg_roles
             WHERE rolcanlogin AND NOT rolsuper AND rolname <> 'umami_app' AND rolname NOT LIKE 'pg\_%' LOOP
      EXECUTE format('GRANT CONNECT, TEMPORARY ON DATABASE %I TO %I', d, r);
    END LOOP;
    EXECUTE format('REVOKE CONNECT, TEMPORARY ON DATABASE %I FROM PUBLIC', d);
  END LOOP;
END $$;
COMMIT;
\c umami
BEGIN;
DO $$
DECLARE t regclass;
BEGIN
  FOR t IN SELECT c.oid::regclass FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','S','f') LOOP
    EXECUTE format('ALTER TABLE %s OWNER TO umami_app', t);
  END LOOP;
END $$;
SELECT 'objects not owned by umami_app: ' || count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','S','f') AND c.relowner <> 'umami_app'::regrole;
COMMIT;
\echo ROLE_SETUP=DONE
