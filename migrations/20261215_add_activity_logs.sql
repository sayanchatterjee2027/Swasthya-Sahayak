CREATE TABLE IF NOT EXISTS activity_logs (
    id SERIAL PRIMARY KEY,
    occurred_at TIMESTAMPTZ NOT NULL,
    event_type VARCHAR(30) NOT NULL,
    action VARCHAR(100) NOT NULL,
    actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    actor_role VARCHAR(30),
    device VARCHAR(15) NOT NULL,
    status_code INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_activity_logs_occurred_at ON activity_logs (occurred_at);
CREATE INDEX IF NOT EXISTS ix_activity_logs_event_type ON activity_logs (event_type);
CREATE INDEX IF NOT EXISTS ix_activity_logs_actor_id ON activity_logs (actor_id);
