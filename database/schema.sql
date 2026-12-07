-- PostgreSQL. Проектная схема; UUID создаёт приложение.
-- Правила прав доступа, состояний и блокировок описаны в docs/database-schema.md.
BEGIN;
CREATE TABLE admins (
 id uuid PRIMARY KEY,
 login varchar(100) NOT NULL UNIQUE CHECK (login = lower(login) AND length(btrim(login)) > 0),
 password_hash text NOT NULL,
 display_name varchar(100) NOT NULL CHECK (length(btrim(display_name)) > 0),
 is_active boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE admin_sessions (
 id uuid PRIMARY KEY,
 admin_id uuid NOT NULL REFERENCES admins(id) ON DELETE RESTRICT,
 token_hash char(64) NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
 created_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL,
 revoked_at timestamptz,
 CHECK (expires_at > created_at)
);
CREATE TABLE events (
 id uuid PRIMARY KEY,
 owner_id uuid NOT NULL REFERENCES admins(id) ON DELETE RESTRICT,
 title varchar(120) NOT NULL CHECK (length(btrim(title)) > 0),
 description varchar(2000) NOT NULL DEFAULT '',
 starts_at timestamptz,
 ends_at timestamptz,
 submission_deadline date,
 event_date date,
 status varchar(10) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','open','closed','archived')),
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK (ends_at IS NULL OR (starts_at IS NOT NULL AND ends_at > starts_at)),
 CONSTRAINT events_calendar_check CHECK (
    (submission_deadline IS NULL AND event_date IS NULL)
    OR (submission_deadline IS NOT NULL AND event_date IS NOT NULL AND event_date >= submission_deadline)
 )
);
CREATE TABLE invite_links (
 id uuid PRIMARY KEY,
 event_id uuid NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
 label varchar(100) NOT NULL DEFAULT '',
 token_hash char(64) NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
 max_visits integer NOT NULL CHECK (max_visits > 0),
 used_visits integer NOT NULL DEFAULT 0 CHECK (used_visits >= 0 AND used_visits <= max_visits),
 expires_at timestamptz,
 revoked_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (event_id,id),
 CHECK (expires_at IS NULL OR expires_at > created_at)
);
CREATE TABLE invite_visits (
 id uuid PRIMARY KEY,
 event_id uuid NOT NULL,
 invite_link_id uuid NOT NULL,
 -- HMAC от ключа открытия, случайного идентификатора браузера и ссылки.
 request_key_hash char(64) NOT NULL CHECK (request_key_hash ~ '^[0-9a-f]{64}$'),
 pass_token_hash char(64) NOT NULL UNIQUE CHECK (pass_token_hash ~ '^[0-9a-f]{64}$'),
 opened_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL,
 UNIQUE (invite_link_id,request_key_hash),
 UNIQUE (event_id,id),
 FOREIGN KEY (event_id,invite_link_id) REFERENCES invite_links(event_id,id) ON DELETE RESTRICT,
 CHECK (expires_at > opened_at)
);
CREATE TABLE participants (
 id uuid PRIMARY KEY,
 event_id uuid NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
 invite_visit_id uuid NOT NULL UNIQUE,
 display_name varchar(50) NOT NULL CHECK (length(btrim(display_name)) > 0),
 status varchar(10) NOT NULL DEFAULT 'active' CHECK (status IN ('active','blocked')),
 joined_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (event_id,id),
 FOREIGN KEY (event_id,invite_visit_id) REFERENCES invite_visits(event_id,id) ON DELETE RESTRICT
);
CREATE TABLE participant_sessions (
 id uuid PRIMARY KEY,
 participant_id uuid NOT NULL REFERENCES participants(id) ON DELETE RESTRICT,
 token_hash char(64) NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
 created_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL,
 revoked_at timestamptz,
 CHECK (expires_at > created_at)
);
CREATE TABLE tracks (
 id uuid PRIMARY KEY,
 provider varchar(20) NOT NULL DEFAULT 'youtube',
 CONSTRAINT tracks_provider_check CHECK (provider IN ('youtube','soundcloud')),
 CONSTRAINT tracks_youtube_id_check CHECK (provider <> 'youtube' OR external_id ~ '^[A-Za-z0-9_-]{11}$'),
 CONSTRAINT tracks_soundcloud_id_check CHECK (provider <> 'soundcloud' OR external_id ~ '^[0-9]{1,20}$'),
 external_id text NOT NULL CHECK (length(btrim(external_id)) > 0),
 title text NOT NULL CHECK (length(btrim(title)) > 0),
 artist_name text,
 uploader_name text NOT NULL,
 permalink_url text NOT NULL,
 artwork_url text,
 duration_ms bigint CHECK (duration_ms IS NULL OR duration_ms >= 0),
 availability varchar(12) NOT NULL DEFAULT 'unknown' CHECK (availability IN ('unknown','playable','preview','blocked','unavailable')),
 fetched_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (provider,external_id)
);
CREATE TABLE event_tracks (
 id uuid PRIMARY KEY,
 event_id uuid NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
 track_id uuid NOT NULL REFERENCES tracks(id) ON DELETE RESTRICT,
 added_by_participant_id uuid,
 added_by_admin_id uuid REFERENCES admins(id) ON DELETE RESTRICT,
 display_title varchar(200),
 status varchar(10) NOT NULL DEFAULT 'active' CHECK (status IN ('active','hidden')),
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (event_id,track_id),
 UNIQUE (event_id,id),
 CHECK ((added_by_participant_id IS NOT NULL)::int + (added_by_admin_id IS NOT NULL)::int = 1),
 FOREIGN KEY (event_id,added_by_participant_id) REFERENCES participants(event_id,id) ON DELETE RESTRICT
);
CREATE TABLE voting_rounds (
 id uuid PRIMARY KEY,
 event_id uuid NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
 round_number integer NOT NULL CHECK (round_number > 0),
 title varchar(120) NOT NULL CHECK (length(btrim(title)) > 0),
 status varchar(10) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','open','closed')),
 automatic boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now(),
 opened_at timestamptz,
 closed_at timestamptz,
 UNIQUE (event_id,round_number),
 UNIQUE (event_id,id),
 CHECK ((status = 'draft' AND opened_at IS NULL AND closed_at IS NULL)
 OR (status = 'open' AND opened_at IS NOT NULL AND closed_at IS NULL)
 OR (status = 'closed' AND opened_at IS NOT NULL AND closed_at IS NOT NULL AND closed_at >= opened_at))
);
CREATE UNIQUE INDEX one_open_round_per_event ON voting_rounds(event_id) WHERE status = 'open';
CREATE UNIQUE INDEX one_automatic_round_per_event ON voting_rounds(event_id) WHERE automatic;
CREATE TABLE round_tracks (
 id uuid PRIMARY KEY,
 event_id uuid NOT NULL,
 round_id uuid NOT NULL,
 event_track_id uuid NOT NULL,
 position integer NOT NULL CHECK (position > 0),
 is_excluded boolean NOT NULL DEFAULT false,
 excluded_at timestamptz,
 exclusion_reason text,
 -- Снимок заполнится при открытии раунда и далее не изменяется.
 title_snapshot text,
 artist_snapshot text,
 UNIQUE (round_id,event_track_id),
 UNIQUE (round_id,position),
 UNIQUE (event_id,id),
 FOREIGN KEY (event_id,round_id) REFERENCES voting_rounds(event_id,id) ON DELETE RESTRICT,
 FOREIGN KEY (event_id,event_track_id) REFERENCES event_tracks(event_id,id) ON DELETE RESTRICT,
 CHECK ((NOT is_excluded AND excluded_at IS NULL AND exclusion_reason IS NULL)
 OR (is_excluded AND excluded_at IS NOT NULL AND exclusion_reason IS NOT NULL AND length(btrim(exclusion_reason)) > 0))
);
CREATE TABLE votes (
 id uuid PRIMARY KEY,
 event_id uuid NOT NULL,
 round_track_id uuid NOT NULL,
 participant_id uuid NOT NULL,
 value varchar(7) NOT NULL CHECK (value IN ('like','dislike','void')),
 version integer NOT NULL DEFAULT 1 CHECK (version > 0),
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (round_track_id,participant_id),
 FOREIGN KEY (event_id,round_track_id) REFERENCES round_tracks(event_id,id) ON DELETE RESTRICT,
 FOREIGN KEY (event_id,participant_id) REFERENCES participants(event_id,id) ON DELETE RESTRICT
);
CREATE TABLE audit_log (
 id uuid PRIMARY KEY,
 event_id uuid NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
 actor_admin_id uuid REFERENCES admins(id) ON DELETE RESTRICT,
 actor_participant_id uuid,
 action varchar(80) NOT NULL,
 entity_type varchar(40) NOT NULL,
 entity_id uuid NOT NULL,
 before_data jsonb,
 after_data jsonb,
 reason text,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK ((actor_admin_id IS NOT NULL)::int + (actor_participant_id IS NOT NULL)::int = 1),
 FOREIGN KEY (event_id,actor_participant_id) REFERENCES participants(event_id,id) ON DELETE RESTRICT
);
CREATE INDEX events_owner_status_idx ON events(owner_id,status,created_at DESC);
CREATE INDEX admin_sessions_admin_idx ON admin_sessions(admin_id);
CREATE INDEX invites_event_idx ON invite_links(event_id);
CREATE INDEX visits_invite_idx ON invite_visits(invite_link_id,opened_at);
CREATE INDEX participants_event_status_idx ON participants(event_id,status,joined_at);
CREATE INDEX participant_sessions_participant_idx ON participant_sessions(participant_id);
CREATE INDEX event_tracks_list_idx ON event_tracks(event_id,status,created_at);
CREATE INDEX event_tracks_catalog_idx ON event_tracks(track_id);
CREATE INDEX round_tracks_event_track_idx ON round_tracks(event_track_id);
CREATE INDEX votes_participant_idx ON votes(participant_id,round_track_id);
CREATE INDEX votes_tally_idx ON votes(round_track_id,value) WHERE value <> 'void';
CREATE INDEX audit_event_time_idx ON audit_log(event_id,created_at DESC);
COMMIT;
