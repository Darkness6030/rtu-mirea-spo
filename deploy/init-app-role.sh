#!/bin/sh
set -eu

export TRACK_VOTE_APP_DB_PASSWORD="$(cat /run/secrets/db_app_password)"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv app_password TRACK_VOTE_APP_DB_PASSWORD
BEGIN;
CREATE ROLE track_vote_app LOGIN PASSWORD :'app_password';
GRANT USAGE ON SCHEMA public TO track_vote_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO track_vote_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO track_vote_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO track_vote_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE ON SEQUENCES TO track_vote_app;
COMMIT;
SQL
