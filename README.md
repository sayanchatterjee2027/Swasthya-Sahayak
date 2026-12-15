# Swasthya Sahayak
### AI-Driven Healthcare Assistance Platform for Rural Communities with Multilingual Medical Communication Support

Patients in rural areas often cannot understand prescriptions, discharge summaries and reports because of language barriers. Swasthya Sahayak stores their health records securely and explains them in simple words in their own language.

| Milestone | Scope | Status |
|---|---|---|
| 1 (Weeks 1-2) | Patient and healthcare information management system | Done |
| 2 (Weeks 3-4) | Medical language translation and simplification engine (with OCR, NLP, symptom guide, knowledge base) | Done, see the limits below |
| 3 (Weeks 5-6) | Voice guidance, medication reminders, emergency information | In progress — reminder records, idempotent dose logs, always-on scheduler, Web Push support, caregiver SMS integration, emergency card, voice health-guide access and personalized follow-up prompts added; deployment credentials and end-to-end delivery validation remain |
| 4 (Weeks 7-8) | Mobile apps, testing, deployment | In progress — mobile PWA, admin analytics and system monitoring implemented; cloud deployment validation pending |

## Technology
Python 3.12+, FastAPI, SQLAlchemy 2, PostgreSQL (SQLite for local demos and tests), JWT authentication with bcrypt, Pydantic, pytest, Docker. The web app is a single HTML page served by the backend. AI features use the OpenAI API when a key is configured and an offline demo mode otherwise.

## Run it

### Local
```bash
python -m venv .venv
.venv\Scripts\activate            # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
```
Create a `.env` file (copy `.env.example`):
```
DATABASE_URL=sqlite:///./demo.db
SECRET_KEY=change-this-to-a-long-random-string
FIRST_ADMIN_PHONE=9000000000
FIRST_ADMIN_EMAIL=admin@example.com
FIRST_ADMIN_PASSWORD=choose-a-strong-password
# Optional: AI features (Milestone 2). Leave the key empty to use the offline demo mode.
AI_PROVIDER=auto
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o-mini
```
Start the server:
```bash
uvicorn app.main:app --reload
```
- Web app: http://localhost:8000/app/
- API documentation (Swagger): http://localhost:8000/docs

Tables are created automatically at startup, and the first admin is created from the `FIRST_ADMIN_*` settings. To start with a clean database, stop the server and delete `demo.db`.

### Free maps for Labs & Test Centres

The app uses MapLibre GL JS and OpenFreeMap tiles, Photon geocoding for typed places, and Overpass for OpenStreetMap healthcare listings. Public facility search checks diagnostic names as well as healthcare tags, retries one alternate Overpass instance on failure, and uses a geographically bounded Photon place search if matching listings are missing. If no exact results are available, related healthcare facilities are shown separately without implying they offer the requested test. No API key, paid account or Google Maps configuration is needed. Searches run only when requested, with short-lived in-memory caching; no automatic background location queries are made. The radius filters public and staff results by straight-line distance. The staff directory is independent of OSM.

Public lookups first use the authenticated same-origin API (/facilities/public-map), avoiding browser CORS problems; older deployments can fall back to browser requests. The server uses a fixed bounding-box query and a bounded in-memory cache. Public endpoints are best-effort services intended for modest usage; they may be throttled or unavailable. The app keeps the staff directory and external OpenStreetMap links usable when public search or map tiles fail. Large deployments should host their own geocoder/Overpass or arrange appropriate service access. OpenStreetMap listings may be incomplete or outdated; confirm test availability directly with the centre. Location and search area are sent to the relevant public mapping services, not patient records.

#### Legacy online facility search API

The Labs & Test Centres page uses free map and staff-directory search only. It no longer displays or calls the optional OpenAI web search feature. The existing authenticated `POST /facilities/online-search` API remains available to existing API clients, and direct calls may incur OpenAI API charges.

### Docker (API + PostgreSQL)
```bash
docker compose up --build
```
The `Dockerfile` must copy the web app folder (`COPY frontend ./frontend`). Pass the AI settings as environment variables in `docker-compose.yml` if you want AI mode. Docker has not been tested with the Milestone 2 changes yet.

### Tests
```bash
pytest -v
```
26 tests use SQLite and never call the real AI service.

## Progressive Web App (PWA)

The web app can be installed on supported Android and desktop browsers. It uses a web app manifest and a service worker to keep the public app shell available after it has been visited once.

### PWA files
- `frontend/manifest.webmanifest`: app name, standalone display mode, colors and install icons.
- `frontend/service-worker.js`: versioned app-shell cache and offline fallback for the app entry page.
- `frontend/icons/icon-192.svg` and `frontend/icons/icon-512.svg`: install icons.
- The page shows connection status and an **Install app** button when the browser offers installation.

### Test the PWA
1. Run the app and open `http://localhost:8000/app/` in Chrome or Edge.
2. Keep the app open once while online so the service worker can install and cache the app shell.
3. Use the browser's install icon/menu, or the **Install app** button when it appears.
4. Reload once, then switch the device/browser offline and revisit `/app/`. The shell should open; server-backed features will still require a connection.
5. For a phone on the same Wi-Fi, use the computer's LAN address and serve over HTTPS. Service workers require a secure context, except on localhost.

**Privacy boundary:** the service worker deliberately does not cache `/api/` responses, authentication requests, prescriptions, reports, uploaded documents, or patient records. Offline mode therefore provides the app shell only; sign-in, records, translation and AI features need a network connection. Do not store real patient records in browser caches or shared-device storage.

## Users and access
Phone number is the main login (email is optional), because many rural patients have no email.

| Role | Can do |
|---|---|
| Patient | Manage their own profile, records, documents and history. Use the AI explanations and the symptom guide. |
| Health worker | Add patients to their care list, then read and add records for those patients. Publish health content. |
| Admin | Everything above for any patient, plus: add new admins, delete users, activate or deactivate accounts, verify health workers, view statistics, and load the starter health content. |

There is no public admin sign-up. A logged-in admin creates other admins from **Users**.

## Milestone 1: Patient and healthcare information management
| Requirement | Where |
|---|---|
| Patient and health worker registration, profiles, language preference | `/auth/register/...`, `/patients/me/profile`, `/workers/me/profile`, `/users/me/language`, `/languages` (23 languages) |
| Prescriptions, discharge summaries, medical reports | `/prescriptions`, `/discharge-summaries`, `/medical-reports` |
| Document upload and storage | `/documents` (PDF, JPG, PNG, WEBP; size and file-content checks; in-page viewer) |
| Patient history | `/history/entries`, `/history/timeline` |
| Healthcare content repository | `/content` |
| Authentication and authorization | JWT, role checks and per-patient access rules in `app/deps.py` |
| Admin portal | `/admin/users`, `/admin/stats`, add admin, delete user, verify workers |

## Milestone 2: Translation and simplification engine
| Module | Code | What it does |
|---|---|---|
| 1. Medical language translation | `app/nlp/translator.py` | Translates the explanation into the patient's language. Medicine names, doses and numbers are copied from the source, never from the translation. |
| 2. Terminology simplification | `app/nlp/simplifier.py` | Turns terms and abbreviations (TDS, hypertension, febrile) into plain words. |
| 3. NLP processing engine | `app/nlp/nlp_engine.py` | Finds the doctor, date, diagnosis, diseases, medicines (dose, how often, when, how long) and treatment instructions. |
| 4. Symptom explanation | `GET /ai/symptoms` | Symptom guide search in the user's language: 10 symptom guides (fever, cough, diarrhoea, headache, vomiting, stomach pain, sore throat, rash, dizziness, burning urine). |
| 5. Multilingual knowledge base | `POST /ai/knowledge/seed`, `/ai/knowledge/translate`, `/content` | 10 more awareness guides (handwashing, mosquitoes, pregnancy, vaccines, child feeding, older people, safe water, diabetes, blood pressure, danger signs). All 20 guides are written by hand in English, Hindi and Bengali. For the other 20 languages an admin translates them with the AI key; they are saved in the database and marked machine-translated. |
| 6. OCR | `app/nlp/ocr.py` | Reads text from an uploaded prescription photo (AI vision, or Tesseract if installed) or a PDF with a text layer. |

**Flow:** upload a document, OCR reads the text, the NLP engine extracts the details, the text is simplified, translated, and shown to the patient. Results are saved so the same text is not translated twice; they are redone when the record changes.

**Endpoints** (all under `/api/v1`)
- `GET /ai/status`: AI mode or offline demo mode.
- `POST /ai/documents/{id}/read`: OCR plus extraction for an uploaded document.
- `POST /ai/extract`: extraction from pasted text.
- `POST /ai/{prescriptions|discharge-summaries|medical-reports}/{id}/explain?language=xx`: explanation in simple words.
- `POST /ai/translate`: free-text translation (AI mode only).
- `GET /ai/symptoms?q=&language=&topics=symptom|info|all`
- `POST /ai/knowledge/seed` (admin): load the 20 starter guides (English, Hindi, Bengali).
- `GET /ai/knowledge/coverage` (admin): how many guides exist in each of the 23 languages.
- `POST /ai/knowledge/translate?language=xx` (admin): translate the missing guides into one language with the AI.

**Two modes**
- **AI mode** (an `OPENAI_API_KEY` is set): translation into the supported languages, and OCR of photos. Use a model your key is allowed to use.
- **Offline demo mode** (no key): reads English prescriptions only and translates only into Hindi and Bengali. Free text such as discharge notes stays in English.

## Web app
Served at `/app/`. Sign in as patient, health worker or admin, with a light and dark mode and a collapsible menu.
- **Patients:** timeline, prescriptions, discharge summaries, reports, documents, history, health content, symptom guide, profile.
- **Health workers:** the same for their assigned patients, plus the patient list.
- **Admin:** overview statistics, user list (email, created time, role, masked password-hash preview), patient detail pages, add admin, delete user.
- **Milestone 2 in the page:** an **Explain in simple words** button on prescriptions, discharge summaries and reports (with a language switcher), **Read details from this file** in the Add prescription form (fills doctor, diagnosis, date and medicines for the user to check), and the **Symptom guide**.

## Project layout
```
app/
  main.py, config.py, database.py, models.py, schemas.py, security.py, deps.py, constants.py
  ai_models.py                     saved explanations table
  routers/                         auth, users, prescriptions, discharge_summaries, medical_reports,
                                   documents, history, content, ai
  nlp/                             ocr, nlp_engine, simplifier, translator, llm, seed_data
frontend/index.html                the web app
tests/                             test_api.py (Milestone 1), test_ai.py (Milestone 2)
docs/                              schema.sql, MILESTONE2.md
Dockerfile, docker-compose.yml, requirements.txt, .env.example
```

## Database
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
    users ||--o{ ai_explanations : has
    prescriptions ||--|{ prescription_items : contains
    documents |o--o{ prescriptions : "scan of"
    documents |o--o{ discharge_summaries : "scan of"
    documents |o--o{ medical_reports : "scan of"
```
`docs/schema.sql` documents the Milestone 1 tables. The `ai_explanations` table (saved explanations) is created automatically at startup.

## Limits and honest notes
- Handwritten prescriptions are often misread. OCR results are always shown for the user to check and are never saved automatically. A wrong medicine name or dose can be dangerous.
- The offline demo mode understands only English prescriptions written in common formats (for example `Tab. Paracetamol 500 mg TDS after food for 5 days`).
- Scanned PDFs are not read; upload them as a photo.
- Translation quality differs between languages. Hindi and Bengali are strongest. Check each language before relying on it.
- The 20 guides are general awareness text. A doctor should review them before real use. Guides translated by the AI are marked machine-translated; a native speaker and a doctor should check them, especially for languages with little AI support (for example Santali, Bodo, Dogri, Kashmiri).
- Explanations are not medical advice, and each one carries a disclaimer.
- Use made-up patients and documents for testing. Do not send real patient data to an outside AI service without permission.
- There are no database migrations yet (tables are created with `create_all`), CORS is open for development, and there is no OTP login.
- The demo runs on SQLite. The PostgreSQL design is in `docs/schema.sql`, but PostgreSQL has not been tested with the Milestone 2 changes.

## Milestone 3: Voice guidance, medication reminders and emergency information

The first implementation slice is available on the `development` branch. See `docs/MILESTONE3.md` for current functionality and limitations.

- Medication reminder schedules can be created, listed, updated, paused and deleted. Schedules use local `HH:MM` time, selected weekdays, start/end dates and a timezone name.
- Patients and authorized health workers/admins can record dose outcomes (`taken`, `skipped`, `missed`) and review the recent dose log. A `missed` status is recorded only when a user explicitly marks it; the app does not infer missed doses.
- Browser voice guidance can read saved reminders aloud and accept a basic voice query where the browser supports Web Speech APIs.
- Emergency information displays details already saved in the patient profile and provides click-to-call links for saved contacts.
- Consent-based caregiver SMS can be sent through Twilio when `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_FROM_NUMBER` are configured; without them, no SMS is sent.
- Browser notifications require permission and the reminder screen to remain open; there is no background scheduler or guaranteed alert delivery while the app is closed/offline. Voice locale codes are configured for all app languages, but actual regional speech support depends on browser/device language packs and is not yet validated across all 23 languages.

## Milestone 3 deployment configuration still required

- Always-on local/Docker deployments run the APScheduler reminder worker automatically. Serverless deployments must call `GET /api/v1/reminders/cron` from an external scheduler using `Authorization: Bearer $REMINDER_CRON_SECRET`.
- Configure `REMINDER_CRON_SECRET`, `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` and `VAPID_SUBJECT` to enable protected serverless dispatch and background Web Push. Configure Twilio credentials separately for caregiver SMS. These values are secrets and must be added by the project owner; they are not committed.
- Apply `migrations/20261210_add_push_and_reminder_idempotency.sql` to existing PostgreSQL databases before relying on the new push-subscription table and unique dose-occurrence index.
- Validate delivery on HTTPS browsers/devices and test supported voice locales before production use.

## Milestone 4: Mobile apps, testing and deployment
Responsive patient and healthcare-worker PWA experiences, administrative analytics and operational monitoring are implemented. Complete production notification checks, Docker/cloud deployment validation, project documentation and final demonstration.


### Doctor directory and appointment booking

- In the admin portal, open **Appointment requests → Doctor directory & appointment timing**. Add a doctor with their actual name, specialty, qualification, clinic, address and registration details where available.
- Select **Manage timing**, enter a start and end date/time, and choose minutes per visit to publish individual slots. Only publish times confirmed by the doctor or clinic. Authorized healthcare workers with Manage appointments permission may manage their own doctor entries; administrators can manage all entries.
- Patients select a listed doctor, choose an available published time and send a booking request. A pending request reserves the slot; care-team confirmation is still required. Cancelling or declining releases the time; rescheduling reserves another published slot with the same doctor.
- Existing free-text appointments remain visible and can be cancelled or managed by staff. They must be rebooked through the directory to change timing. No example doctors or unverified appointment times are seeded.
- The new tables are created by the application startup's `Base.metadata.create_all`. For managed PostgreSQL deployments where the app user cannot create tables, apply `migrations/20261214_add_doctor_directory.sql` with an appropriately authorized database user before deploying. No existing appointment rows are replaced.

Verified, active Healthcare Worker Records with the worker type **Doctor** are automatically included in the appointment provider directory on access. The worker account supplies the doctor's name, clinic, registration number, languages and district/state; private contact details are not included. Add appointment-specific specialty, qualifications, clinic address and confirmed time slots using the directory. Deactivated/unverified doctors and workers who change their type cease to accept bookings; existing appointments are preserved. Changing a verified worker's type or medical registration number requires re-verification. The additive link table is created by application startup; manual PostgreSQL migration: `migrations/20261214_link_worker_doctors.sql` (apply after the doctor directory migration).

### Remembered device sessions

The sign-in screen defaults to **Keep me signed in**. On a personal device the
PWA can reopen after a browser restart without asking for the password again,
for up to `REMEMBERED_SESSION_DAYS` (30 days by default). Uncheck the option on
a shared device. The server stores a hashed, revocable session credential;
the browser stores the credential in an HttpOnly, same-origin cookie, not in
localStorage. Access JWTs are renewed while the device session remains valid.
Logout, account deactivation, deletion and password changes/reset revoke the
corresponding session(s). The session table is created at startup by the
existing SQLAlchemy schema initialization. Existing users sign in once after
this upgrade. Deployment requires HTTPS for persistent cookies; HTTP
localhost is supported for development.

### Admin System Monitoring (Milestone 4)

Open **System Monitoring** from the admin sidebar. The page shows aggregate API request volume, mean and maximum processing latency, 4xx client errors, 5xx server errors and error rate (1 hour, 24 hours or 7 days). It also checks database connectivity and reports current server-instance uptime, the last AI model access check, the reminder scheduler heartbeat, and the configured Web Push/SMS services. It refreshes every 30 seconds while visible; AI checks are manually triggered and use a model lookup, not a generation request.

`GET /api/v1/admin/system-monitoring?hours=24` and `POST /api/v1/admin/system-monitoring/check-ai` require admin authentication. Public `/health` returns HTTP 503 if a database connection probe fails, without exposing connection details. Metrics are minute-level anonymous database aggregates (seven-day retention, hourly opportunistic cleanup), not a full external uptime monitor. Request processing is measured to response headers; errors outside the application, unavailable metric storage and unrecorded traffic are not captured. Uptime is per answering instance; metrics combined across instances sharing the database are not isolated by deployment. Scheduler checks are stale after five minutes; a successful dispatch does not prove device delivery. Web Push and SMS badges report configuration only. An AI model lookup verifies access, not remaining generation quota. Provider keys, prompts, URLs and patient identifiers are never stored in these monitoring tables.

New tables are created by SQLAlchemy on startup. If the deployed database user has no DDL rights, apply `migrations/20261215_add_system_monitoring.sql`. No secrets or deployment settings are changed by this feature.
