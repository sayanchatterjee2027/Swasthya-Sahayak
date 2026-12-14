-- Additive migration. Existing appointment rows retain their original details.
CREATE TABLE IF NOT EXISTS appointment_doctors (
    id SERIAL PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    specialty VARCHAR(100) NOT NULL,
    qualification VARCHAR(150),
    facility_name VARCHAR(200) NOT NULL,
    address VARCHAR(300),
    registration_number VARCHAR(100),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    CONSTRAINT uq_appointment_doctor_facility UNIQUE (name, facility_name)
);
CREATE TABLE IF NOT EXISTS appointment_slots (
    id SERIAL PRIMARY KEY,
    doctor_id INTEGER NOT NULL REFERENCES appointment_doctors(id) ON DELETE CASCADE,
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_doctor_slot_start UNIQUE (doctor_id, starts_at)
);
CREATE INDEX IF NOT EXISTS ix_appointment_slots_doctor_id ON appointment_slots(doctor_id);
CREATE INDEX IF NOT EXISTS ix_appointment_slots_starts_at ON appointment_slots(starts_at);
CREATE TABLE IF NOT EXISTS appointment_slot_bookings (
    appointment_id INTEGER PRIMARY KEY REFERENCES appointments(id) ON DELETE CASCADE,
    slot_id INTEGER NOT NULL UNIQUE REFERENCES appointment_slots(id) ON DELETE RESTRICT
);
