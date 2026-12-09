-- Prevent the same scheduled reminder occurrence from generating duplicate alerts.
-- Apply this migration to the existing PostgreSQL database before deploying this revision.
ALTER TABLE medication_reminders
ADD COLUMN IF NOT EXISTS last_notified_for TIMESTAMPTZ NULL;
