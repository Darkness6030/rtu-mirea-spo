BEGIN;
ALTER TABLE tracks DROP CONSTRAINT IF EXISTS tracks_soundcloud_id_check;
ALTER TABLE tracks ADD CONSTRAINT tracks_soundcloud_id_check
  CHECK (provider <> 'soundcloud' OR external_id ~ '^[0-9]{1,20}$');
COMMIT;
