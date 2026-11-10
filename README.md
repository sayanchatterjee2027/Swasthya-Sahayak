# AI-Driven Healthcare Assistance Platform for Rural Communities
## Milestone 1 - Patient & Healthcare Information Management System (Weeks 1-2)

FastAPI + PostgreSQL backend: user management, healthcare information repository,
document management and patient history, with JWT authentication and role-based access.

## Requirement coverage

| Project requirement | Where it is implemented |
|---|---|
| Patient registration | `POST /auth/register/patient` |
| Healthcare worker registration | `POST /auth/register/healthcare-worker` (admin verifies via `PATCH /admin/workers/{id}/verify`) |
| Profile management | `GET/PUT /patients/me/profile`, `GET/PUT /workers/me/profile`, `PUT /users/me` |
| Language preference configuration | `GET /languages`, `PUT /users/me/language` (also set at registration) |
| Prescription management | `/prescriptions` (CRUD, with medicine line-items) |
| Discharge summary upload | `/discharge-summaries` (CRUD) + `/documents` for the scanned file |
| Medical report management | `/medical-reports` (CRUD, filter by type) |
| Healthcare content repository | `/content` (CRUD, filter by category/language/search; draft vs published) |
| Upload medical documents | `POST /documents` (PDF/JPG/PNG/WEBP, size + magic-byte checks) |
| Store healthcare records | PostgreSQL tables (see `docs/schema.sql`) + `uploads/<patient_id>/` for files |
| Patient history management | `/history/entries` + combined `GET /history/timeline` |
| FastAPI setup | `app/main.py`, routers in `app/routers/` |
| PostgreSQL database design | `app/models.py`, `docs/schema.sql`, ER diagram below |
| Authentication & authorization | JWT (`app/security.py`), roles + per-patient access rules (`app/deps.py`) |
| REST API development | Interactive docs at `/docs` (Swagger) and `/redoc` |

## Run it

### Option A - Docker (API + PostgreSQL)
```bash
docker compose up --build
```
API: http://localhost:8000 - Swagger UI: http://localhost:8000/docs
A first admin is created from the `FIRST_ADMIN_*` settings (default phone `9000000000`, password `ChangeMe123` - change it).

### Option B - local
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # edit DATABASE_URL / SECRET_KEY
createdb healthcare                                     # or create the DB in pgAdmin
uvicorn app.main:app --reload
```
Tables are created automatically at startup.

### Run the tests (uses SQLite, no PostgreSQL needed)
```bash
pytest -v
```

## Quick walkthrough (Swagger at /docs)
1. `POST /auth/register/patient` - e.g. phone `9876543210`, `preferred_language: "bn"`.
2. Click **Authorize** (top right) and log in with phone (or email) + password.
3. `POST /documents` - upload a prescription PDF/photo.
4. `POST /prescriptions` - add the medicines (name, dosage, frequency, timing).
5. `GET /history/timeline` - see everything in one chronological view.

## Roles and access rules
| Role | Can do |
|---|---|
| **patient** | Manage only their own profile, records, documents, history. Read published content. |
| **healthcare_worker** | Add patients to their care list (`POST /workers/me/patients/{id}`); then read/create/edit those patients' records. Create and edit own health content. |
| **admin** | Everything: list/deactivate users, verify workers, assign patients to workers, edit any content, `GET /admin/stats`. |

Login identifier is **phone number or email** - rural patients often have no email, so email is optional.

## ER diagram
```mermaid
erDiagram
    users ||--o| patient_profiles : has
    users ||--o| worker_profiles : has
    users ||--o{ patient_worker_links : "patient / worker"
    users ||--o{ documents : owns
    users ||--o{ prescriptions : has
    users ||--o{ discharge_summaries : has
    users ||--o{ medical_reports : has
    users ||--o{ history_entries : has
    users ||--o{ health_content : authors
    prescriptions ||--|{ prescription_items : contains
    documents |o--o{ prescriptions : "scan of"
    documents |o--o{ discharge_summaries : "scan of"
    documents |o--o{ medical_reports : "scan of"
```

## Project layout
```
app/
  main.py            app setup, startup (create tables, seed admin), router registration
  config.py          settings from environment / .env
  database.py        SQLAlchemy engine + session
  models.py          database tables
  schemas.py         request/response validation (Pydantic)
  security.py        password hashing (bcrypt) + JWT
  deps.py            current user, role checks, patient-access rules
  constants.py       roles, languages, categories, allowed upload types
  routers/           auth, users, prescriptions, discharge_summaries,
                     medical_reports, documents, history, content
tests/               pytest suite (auth, access control, CRUD, uploads, timeline)
docs/schema.sql      PostgreSQL schema
Dockerfile, docker-compose.yml, .env.example
```

## Design notes
- `original_language` is stored on prescriptions, discharge summaries and reports so the Milestone 2 translation engine knows the source language.
- `prescription_items` stores medicines as structured rows (name, dosage, frequency, duration, timing) - this feeds the Milestone 2 entity extraction and the Milestone 3 reminder scheduler.
- Patient profile has `caregiver_name/phone` ready for Milestone 3 caregiver notifications.
- Uploaded files get random server-side names, are type-checked by extension, content-type and magic bytes, and are only served through an authorised endpoint.

## Known limitations / next steps
- No Alembic migrations yet (tables are created with `create_all`); add Alembic before changing the schema on a live database.
- CORS is open (`*`) for development - restrict it in production.
- No rate limiting / refresh tokens / OTP login yet.
