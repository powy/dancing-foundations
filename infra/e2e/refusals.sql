-- The three databases a start is refused on (ADR-0080), made on the server of `postgres-refusals`
-- once `app` is migrated there. Run as the server's administrator by `prepare-refusals`.
--   unmigrated:    never migrated, so it holds no project identity;
--   behind:        the migrated database with one series' recorded revision removed, so the
--                  database is behind the code;
--   other_project: the migrated database that says it belongs to another project;
--   control:       the migrated database, left as it is: a process starts on it, which shows
--                  that the server, the roles and the addresses work and the refusals are real.
\getenv owner DB_OWNER_USER
\getenv app DB_APP_USER

SELECT format('CREATE DATABASE unmigrated OWNER %I', :'owner') \gexec
SELECT format('CREATE DATABASE behind TEMPLATE app OWNER %I', :'owner') \gexec
SELECT format('CREATE DATABASE other_project TEMPLATE app OWNER %I', :'owner') \gexec
SELECT format('CREATE DATABASE control TEMPLATE app OWNER %I', :'owner') \gexec

-- A new database is closed to everyone but the two roles, as `app` is.
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', d)
  FROM unnest(ARRAY['unmigrated', 'behind', 'other_project', 'control']) AS d \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I, %I', d, :'owner', :'app')
  FROM unnest(ARRAY['unmigrated', 'behind', 'other_project', 'control']) AS d \gexec

\connect behind
DELETE FROM alembic_version
 WHERE version_num = (SELECT min(version_num) FROM alembic_version);

\connect other_project
UPDATE project_identity SET name = 'other-project';
