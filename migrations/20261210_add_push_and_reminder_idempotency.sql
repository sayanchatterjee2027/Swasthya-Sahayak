-- Milestone 3: durable device subscriptions and idempotent dose occurrence logs.
-- Safe to apply after the existing reminder table migration.

CREATE TABLE IF NOT EXISTS push_subscriptions (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    endpoint TEXT NOT NULL,
    p256dh VARCHAR(255) NOT NULL,
    auth VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_push_subscription_endpoint UNIQUE (endpoint)
);
CREATE INDEX IF NOT EXISTS ix_push_subscriptions_user_id ON push_subscriptions(user_id);

-- Keep the earliest outcome if older versions wrote duplicate entries for one occurrence.
DELETE FROM medication_reminder_logs older
USING medication_reminder_logs newer
WHERE older.reminder_id = newer.reminder_id
  AND older.scheduled_for = newer.scheduled_for
  AND older.id > newer.id;

CREATE UNIQUE INDEX IF NOT EXISTS uq_medication_reminder_occurrence
ON medication_reminder_logs(reminder_id, scheduled_for);
