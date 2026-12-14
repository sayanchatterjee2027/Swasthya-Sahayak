-- Preserve an appointment provider identity even if its linked worker leaves.
CREATE TABLE IF NOT EXISTS appointment_doctor_workers (
    doctor_id INTEGER PRIMARY KEY REFERENCES appointment_doctors(id) ON DELETE CASCADE,
    worker_id INTEGER UNIQUE REFERENCES users(id) ON DELETE SET NULL
);
