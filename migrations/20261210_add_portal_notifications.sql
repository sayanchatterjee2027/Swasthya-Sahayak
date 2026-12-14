-- Private seven-day portal notification inbox.
CREATE TABLE IF NOT EXISTS portal_notifications (
    id SERIAL PRIMARY KEY,
    recipient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    patient_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    category VARCHAR(30) NOT NULL,
    title VARCHAR(150) NOT NULL,
    message VARCHAR(300) NOT NULL,
    route VARCHAR(40) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    read_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_portal_notifications_recipient_id ON portal_notifications(recipient_id);
CREATE INDEX IF NOT EXISTS ix_portal_notifications_patient_id ON portal_notifications(patient_id);
CREATE INDEX IF NOT EXISTS ix_portal_notifications_created_at ON portal_notifications(created_at);
