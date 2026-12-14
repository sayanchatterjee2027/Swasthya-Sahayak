-- Self-registration requests awaiting administrator approval.
CREATE TABLE IF NOT EXISTS worker_registration_requests (
    id SERIAL PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    phone VARCHAR(20) NOT NULL,
    email VARCHAR(255),
    hashed_password VARCHAR(255) NOT NULL,
    preferred_language VARCHAR(5) NOT NULL DEFAULT 'en',
    profile_json TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_worker_registration_requests_phone ON worker_registration_requests(phone);
CREATE INDEX IF NOT EXISTS ix_worker_registration_requests_status ON worker_registration_requests(status);
