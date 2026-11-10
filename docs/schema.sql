-- PostgreSQL schema - Milestone 1 (Patient & Healthcare Information Management System)
-- The application creates these tables automatically on startup (SQLAlchemy create_all);
-- this file documents the design and can also be run manually: psql -d healthcare -f docs/schema.sql

CREATE TABLE users (
    id                  SERIAL PRIMARY KEY,
    phone               VARCHAR(20)  NOT NULL UNIQUE,
    email               VARCHAR(255) UNIQUE,
    hashed_password     VARCHAR(255) NOT NULL,
    full_name           VARCHAR(150) NOT NULL,
    role                VARCHAR(30)  NOT NULL,            -- patient | healthcare_worker | admin
    preferred_language  VARCHAR(5)   NOT NULL DEFAULT 'en',
    is_active           BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX ix_users_role ON users(role);

CREATE TABLE patient_profiles (
    id                       SERIAL PRIMARY KEY,
    user_id                  INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    date_of_birth            DATE,
    gender                   VARCHAR(10),
    blood_group              VARCHAR(5),
    address                  TEXT,
    village                  VARCHAR(100),
    district                 VARCHAR(100),
    state                    VARCHAR(100),
    pin_code                 VARCHAR(10),
    allergies                TEXT,
    chronic_conditions       TEXT,
    emergency_contact_name   VARCHAR(150),
    emergency_contact_phone  VARCHAR(20),
    caregiver_name           VARCHAR(150),
    caregiver_phone          VARCHAR(20)
);

CREATE TABLE worker_profiles (
    id                  SERIAL PRIMARY KEY,
    user_id             INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    worker_type         VARCHAR(20) NOT NULL DEFAULT 'other',  -- asha | anm | nurse | doctor | pharmacist | other
    registration_number VARCHAR(100),
    facility_name       VARCHAR(200),
    village             VARCHAR(100),
    district            VARCHAR(100),
    state               VARCHAR(100),
    languages_spoken    VARCHAR(200),                           -- comma separated codes, e.g. 'bn,hi,en'
    is_verified         BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE patient_worker_links (
    id          SERIAL PRIMARY KEY,
    patient_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    worker_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_patient_worker UNIQUE (patient_id, worker_id)
);
CREATE INDEX ix_pwl_patient ON patient_worker_links(patient_id);
CREATE INDEX ix_pwl_worker  ON patient_worker_links(worker_id);

CREATE TABLE documents (
    id                SERIAL PRIMARY KEY,
    patient_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    uploaded_by_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    document_type     VARCHAR(30)  NOT NULL DEFAULT 'other',
    original_filename VARCHAR(255) NOT NULL,
    stored_filename   VARCHAR(255) NOT NULL,
    content_type      VARCHAR(100) NOT NULL,
    size_bytes        INTEGER      NOT NULL,
    description       TEXT,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX ix_documents_patient ON documents(patient_id);
CREATE INDEX ix_documents_type    ON documents(document_type);

CREATE TABLE prescriptions (
    id               SERIAL PRIMARY KEY,
    patient_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    recorded_by_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    document_id      INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    doctor_name      VARCHAR(150),
    hospital_name    VARCHAR(200),
    prescribed_date  DATE NOT NULL DEFAULT CURRENT_DATE,
    diagnosis        TEXT,
    notes            TEXT,
    original_language VARCHAR(5) NOT NULL DEFAULT 'en',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_prescriptions_patient ON prescriptions(patient_id);

CREATE TABLE prescription_items (
    id               SERIAL PRIMARY KEY,
    prescription_id  INTEGER NOT NULL REFERENCES prescriptions(id) ON DELETE CASCADE,
    medicine_name    VARCHAR(200) NOT NULL,
    dosage           VARCHAR(100),
    frequency        VARCHAR(100),
    duration_days    INTEGER,
    timing           VARCHAR(100),
    instructions     TEXT
);
CREATE INDEX ix_rx_items_rx ON prescription_items(prescription_id);

CREATE TABLE discharge_summaries (
    id                        SERIAL PRIMARY KEY,
    patient_id                INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    recorded_by_id            INTEGER REFERENCES users(id) ON DELETE SET NULL,
    document_id               INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    hospital_name             VARCHAR(200),
    doctor_name               VARCHAR(150),
    admission_date            DATE,
    discharge_date            DATE NOT NULL DEFAULT CURRENT_DATE,
    diagnosis                 TEXT,
    treatment_summary         TEXT,
    medications_on_discharge  TEXT,
    follow_up_instructions    TEXT,
    follow_up_date            DATE,
    original_language         VARCHAR(5) NOT NULL DEFAULT 'en',
    created_at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at                TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_discharge_patient ON discharge_summaries(patient_id);

CREATE TABLE medical_reports (
    id                SERIAL PRIMARY KEY,
    patient_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    recorded_by_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    document_id       INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    report_type       VARCHAR(100) NOT NULL,
    title             VARCHAR(200) NOT NULL,
    report_date       DATE NOT NULL DEFAULT CURRENT_DATE,
    lab_name          VARCHAR(200),
    findings          TEXT,
    summary           TEXT,
    original_language VARCHAR(5) NOT NULL DEFAULT 'en',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_reports_patient ON medical_reports(patient_id);

CREATE TABLE health_content (
    id             SERIAL PRIMARY KEY,
    created_by_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    title          VARCHAR(250) NOT NULL,
    body           TEXT NOT NULL,
    category       VARCHAR(30) NOT NULL DEFAULT 'general',
    language       VARCHAR(5)  NOT NULL DEFAULT 'en',
    tags           VARCHAR(300),
    is_published   BOOLEAN NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_content_category ON health_content(category);
CREATE INDEX ix_content_language ON health_content(language);

CREATE TABLE history_entries (
    id              SERIAL PRIMARY KEY,
    patient_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    recorded_by_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    entry_type      VARCHAR(30)  NOT NULL,   -- condition | surgery | allergy | immunization | family_history | visit | other
    title           VARCHAR(200) NOT NULL,
    description     TEXT,
    event_date      DATE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_history_patient ON history_entries(patient_id);
CREATE INDEX ix_history_type    ON history_entries(entry_type);
