BEGIN;
ALTER TABLE tracks ALTER COLUMN provider SET DEFAULT 'youtube';
ALTER TABLE tracks DROP CONSTRAINT IF EXISTS tracks_provider_check;
ALTER TABLE tracks ADD CONSTRAINT tracks_provider_check CHECK (provider IN ('youtube','soundcloud'));
ALTER TABLE tracks DROP CONSTRAINT IF EXISTS tracks_youtube_id_check;
ALTER TABLE tracks ADD CONSTRAINT tracks_youtube_id_check
  CHECK (provider <> 'youtube' OR external_id ~ '^[A-Za-z0-9_-]{11}$');
COMMIT;
