# Milestone 3: Voice guidance, medication reminders and emergency information

## Implemented on development

### Medication reminder records
- Authenticated CRUD endpoints under `/api/v1/reminders`.
- Patient self-access and existing health-worker/admin patient-access checks are reused.
- Each reminder stores medicine name, optional prescribed dose/instructions, local reminder time, weekdays, start/end dates, IANA timezone name, active state and caregiver-alert preference.
- Dose outcomes are explicitly recorded as `taken`, `skipped` or `missed` by an authenticated user.
- A missed dose is not inferred automatically and the app does not recommend doubling or changing a dose.

### Voice guidance
- The reminder screen can read saved reminder details using browser speech synthesis.
- A basic voice query uses the browser Speech Recognition API when available. Browser/device language support varies; this is not guaranteed across all 23 application languages.
- The browser may require microphone permission and a secure HTTPS context.

### Emergency information
- `GET /api/v1/reminders/emergency` returns the authenticated patient's saved contact and health profile details; staff must have existing access to the selected patient.
- The web screen presents a quick-reference card and click-to-call links for saved emergency/caregiver contacts.
- It does not dispatch emergency services. Users in immediate danger must contact local emergency services or attend an emergency department.

## API

- `POST /reminders`: create a schedule.
- `GET /reminders?patient_id=&active_only=`: list schedules.
- `PUT /reminders/{id}`: update/pause a schedule.
- `DELETE /reminders/{id}`: delete a schedule and its dose log.
- `POST /reminders/{id}/logs`: record a user-confirmed dose outcome.
- `GET /reminders/{id}/logs`: review the latest dose outcomes.
- `GET /reminders/emergency?patient_id=`: read saved emergency details.

All endpoints are under `/api/v1`.

## Important limitations — not production-complete

- Reminder schedules are persisted, but no background scheduler currently triggers them.
- No notification is guaranteed when the browser/PWA is closed or the device is offline.
- Caregiver-alert preference is stored and validated against saved contact details, but SMS, WhatsApp, email or push delivery is not wired up. No caregiver message is sent by this version.
- Missed-dose status is user-entered; automatic missed-dose detection is not implemented.
- Voice query relies on browser Web Speech support and currently performs simple matching against saved medicine names; it is not a medical chatbot and does not change treatment instructions.
- Voice availability and quality depend on browser/device language packs. Do not claim all 23 languages work for speech until tested.
- Emergency information is only as accurate as the patient's saved profile. Keep contact information current.
- Use synthetic patient data for testing. Have clinicians review patient-facing health content before real-world use.

## Database note

The two new SQLAlchemy models are created by the app's existing `Base.metadata.create_all` startup process:
- `medication_reminders`
- `medication_reminder_logs`

No existing patient, prescription, document or profile records are intentionally modified by these additions.
