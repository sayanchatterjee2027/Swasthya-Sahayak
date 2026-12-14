# Milestone 3: Voice guidance, medication reminders and emergency information

## Implemented on development

### Stage 1 — multilingual voice guidance
- Text-to-speech and basic voice queries use the browser Web Speech APIs and select a locale from the patient's preferred language code.
- Locale mappings are configured for the application's supported language codes. Actual recognition and voice availability still depend on the browser, operating system and installed language packs; some codes use a fallback locale and must not be described as fully validated regional speech support.
- Voice queries only match words against saved medicine names. They do not diagnose symptoms, recommend treatment or modify prescriptions.

### Medication reminder records
- Authenticated CRUD endpoints under `/api/v1/reminders`.
- Patient self-access and existing health-worker/admin patient-access checks are reused.
- Each reminder stores medicine name, optional prescribed dose/instructions, local reminder time, weekdays, start/end dates, IANA timezone name, active state and caregiver-alert preference.
- Dose outcomes can be recorded as `taken`, `skipped` or `missed` by an authenticated user; the due checker can also record an unconfirmed dose as `missed` after its grace period.
- The due-reminder endpoint returns each scheduled occurrence once while the reminder screen is being polled. An unconfirmed occurrence is recorded as `missed` after a 60-minute grace period. The user can review the log; the app never recommends doubling or changing a dose.

### Voice guidance
- The reminder screen can read saved reminder details using browser speech synthesis.
- A basic voice query uses the browser Speech Recognition API when available. Browser/device language support varies; this is not guaranteed across all 23 application languages.
- The browser may require microphone permission and a secure HTTPS context.

### Emergency information
- `GET /api/v1/reminders/emergency` returns the authenticated patient's saved contact and health profile details; staff must have existing access to the selected patient.
- The web screen presents a quick-reference card and click-to-call links for saved emergency/caregiver contacts, plus an ambulance call shortcut (108 for the India-focused app).
- A staff-managed facility directory supports district/state search and optional GPS distance sorting. Only entries added by authorized admin/health-worker accounts are shown; no facility is invented or geocoded.
- The emergency screen displays published `first_aid` health-content entries in the selected website language when available. Content must be clinician-reviewed before real-world use.
- It does not dispatch emergency services. Users in immediate danger must contact local emergency services or attend an emergency department.

## API

- `POST /reminders`: create a schedule.
- `GET /reminders?patient_id=&active_only=`: list schedules.
- `PUT /reminders/{id}`: update/pause a schedule.
- `DELETE /reminders/{id}`: delete a schedule and its dose log.
- `POST /reminders/{id}/logs`: record a user-confirmed dose outcome.
- `GET /reminders/{id}/logs`: review the latest dose outcomes.
- `GET /reminders/due?patient_id=`: foreground fallback for due occurrences.
- `GET /reminders/cron`: protected all-patient scheduler dispatch; requires `REMINDER_CRON_SECRET`.
- `GET /reminders/push/public-key`, `POST /reminders/push/subscriptions`, `DELETE /reminders/push/subscriptions`: manage a signed-in user's PWA push subscription.
- `GET /reminders/emergency?patient_id=`: read saved emergency details.
- `/facilities`: staff-managed create/update/deactivate API; authenticated directory search by district/state/text or GPS coordinates and radius.
- `GET /content?category=first_aid&language=`: published first-aid guidance shown on the emergency page.
- `GET /ai/recommendations?patient_id=&language=`: personalized non-diagnostic health education and medication follow-up prompts.

All endpoints are under `/api/v1`.

### Background notification delivery added on development
- Always-on local/Docker deployments run an APScheduler job every minute and dispatch due reminders without requiring the reminder page to stay open.
- Serverless deployments do not keep a process alive. They must call `GET /api/v1/reminders/cron` from an external scheduler with `Authorization: Bearer <REMINDER_CRON_SECRET>`. The endpoint returns 503 until the secret is configured and 401 for an invalid token.
- PWA Web Push support is implemented through authenticated subscription endpoints and service-worker `push` / `notificationclick` handlers. Configure `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, and `VAPID_SUBJECT`; users must grant notification permission and subscribe each device.
- The foreground reminder-page poll remains as a fallback. Dose outcomes are idempotent per scheduled occurrence; corrections update the existing occurrence instead of creating another log.
- A new `/api/v1/ai/recommendations` endpoint returns non-diagnostic follow-up prompts from the patient's own saved profile and recent dose log. Patient and authorized staff access rules are enforced.
- Voice Assistant accepts explicit requests such as “read the health guide about fever” and searches published symptom/health education content in the selected voice language before speaking it.

## Important limitations — not production-complete

- Background scheduling is automatic only for an always-on local/Docker process. Vercel/serverless needs an external scheduled caller for `/reminders/cron`; a Preview deployment does not run a persistent worker.
- Web Push and caregiver SMS require deployment credentials. No credentials or Vercel environment settings are created or changed by the code commit. Until VAPID is configured, only foreground browser notifications are available. Until Twilio is configured, caregiver SMS is not sent.
- End-to-end delivery must be verified with real HTTPS browser subscriptions and configured VAPID/Twilio credentials before describing notifications as production-ready.
- Browser notifications require permission. Background Web Push requires VAPID configuration and a per-device subscription.
- Caregiver SMS is optional and uses Twilio only when `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_FROM_NUMBER` are configured. The user must enable the caregiver-alert preference and have a saved caregiver/emergency phone. Without credentials, no SMS is sent. WhatsApp/email/push-to-caregiver are not implemented.
- Missed-dose detection records an unconfirmed occurrence as missed after 60 minutes when the scheduler runs. It is not a clinical assessment and can be delayed if an external serverless scheduler is not configured.
- Voice health-guide access searches published health education content. General voice queries still rely on browser Web Speech support and the health assistant; this is not a diagnostic tool and does not change treatment instructions.
- Locale codes are configured for the app's 23 languages, but actual speech recognition/synthesis support is browser/device dependent. Some language codes map to fallback locales; test each target browser and language before claiming full regional-language support.
- Emergency information is only as accurate as the patient's saved profile. Keep contact information current.
- Use synthetic patient data for testing. Have clinicians review patient-facing health content before real-world use.

## Database note

The reminder, push subscription and healthcare facility tables are registered through SQLAlchemy metadata. Existing PostgreSQL deployments need `migrations/20261207_add_reminder_notification_dedup.sql` and `migrations/20261210_add_push_and_reminder_idempotency.sql` and `migrations/20261210_add_healthcare_facilities.sql` applied. The latter creates `push_subscriptions` and a unique index for one dose log per scheduled occurrence. Existing patient, prescription, document and profile records are not intentionally modified.
