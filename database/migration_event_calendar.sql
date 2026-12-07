BEGIN;
ALTER TABLE events ADD COLUMN IF NOT EXISTS submission_deadline date;
ALTER TABLE events ADD COLUMN IF NOT EXISTS event_date date;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_constraint WHERE conrelid = 'events'::regclass
            AND conname = 'events_calendar_check'
    ) THEN
        ALTER TABLE events ADD CONSTRAINT events_calendar_check CHECK (
            (submission_deadline IS NULL AND event_date IS NULL)
            OR (submission_deadline IS NOT NULL AND event_date IS NOT NULL AND event_date >= submission_deadline)
        );
    END IF;
END $$;
ALTER TABLE voting_rounds ADD COLUMN IF NOT EXISTS automatic boolean NOT NULL DEFAULT false;
CREATE UNIQUE INDEX IF NOT EXISTS one_automatic_round_per_event
    ON voting_rounds(event_id) WHERE automatic;
COMMIT;
