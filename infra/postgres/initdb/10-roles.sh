#!/bin/bash
# Creates the database roles (ADR-0081). The PostgreSQL image runs this once, when it
# initializes an empty data directory, as the bootstrap superuser, against POSTGRES_DB.
# Role names and passwords come from the container's environment (ADR-0035).
#
# - owner role: runs the migrations and owns every object. Not a superuser.
# - application role: used by the API. Owns nothing, creates nothing, and is no member of
#   the owner role, so it cannot `SET ROLE` to it.
# - test-only administrator role: created only when DB_TEST_ADMIN_USER is set, which only
#   the test server does. It creates and drops the test databases (ADR-0031).
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv owner DB_OWNER_USER
\getenv owner_password DB_OWNER_PASSWORD
\getenv app DB_APP_USER
\getenv app_password DB_APP_PASSWORD

SELECT format(
  'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',
  :'owner', :'owner_password') \gexec
SELECT format(
  'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',
  :'app', :'app_password') \gexec

-- The owner owns the database and its schema; only the two roles may connect, and
-- nothing is created or temporary by default for anyone else.
SELECT format('ALTER DATABASE %I OWNER TO %I', current_database(), :'owner') \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I, %I', current_database(), :'owner', :'app') \gexec

-- Rights on tables come with the migrations that create them (ADR-0081): the
-- application role may only look into the schema.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
SELECT format('GRANT USAGE ON SCHEMA public TO %I', :'app') \gexec
SQL

# The test server only. `CREATEDB` lets the role clone and drop databases; membership in
# the owner role, with its rights, lets it copy a template the owner owns and make the
# clones belong to the owner. PostgreSQL refuses a copy to any other non-superuser.
if [ -n "${DB_TEST_ADMIN_USER:-}" ]; then
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv owner DB_OWNER_USER
\getenv test_admin DB_TEST_ADMIN_USER
\getenv test_admin_password DB_TEST_ADMIN_PASSWORD

SELECT format(
  'CREATE ROLE %I LOGIN CREATEDB PASSWORD %L NOSUPERUSER NOCREATEROLE NOREPLICATION NOBYPASSRLS',
  :'test_admin', :'test_admin_password') \gexec
SELECT format('GRANT %I TO %I WITH INHERIT TRUE, SET TRUE', :'owner', :'test_admin') \gexec
SQL
fi
