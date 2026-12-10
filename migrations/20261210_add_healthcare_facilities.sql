-- Milestone 3: staff-curated healthcare facility directory.
CREATE TABLE IF NOT EXISTS healthcare_facilities (
    id SERIAL PRIMARY KEY,
    name VARCHAR(200) NOT NULL,
    facility_type VARCHAR(30) NOT NULL DEFAULT 'hospital',
    phone VARCHAR(20),
    emergency_phone VARCHAR(20),
    address TEXT,
    village VARCHAR(100),
    district VARCHAR(100),
    state VARCHAR(100),
    pin_code VARCHAR(10),
    services TEXT,
    opening_hours VARCHAR(200),
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_healthcare_facilities_district ON healthcare_facilities(district);
CREATE INDEX IF NOT EXISTS ix_healthcare_facilities_state ON healthcare_facilities(state);
