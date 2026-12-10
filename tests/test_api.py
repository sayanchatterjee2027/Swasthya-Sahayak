from .conftest import API, login, register_patient, register_worker

PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"


# ---------- auth & users ----------
def test_register_and_login_patient(client):
    # Direct patient self-registration is intentionally disabled; test fixtures
    # create the patient through the authorized admin account workflow.
    denied = client.post(f"{API}/auth/register/patient", json={
        "full_name": "Blocked Patient", "phone": "9876500000",
        "password": "Passw0rd!", "preferred_language": "bn"
    })
    assert denied.status_code == 403
    r = register_patient(client, profile={"gender": "female", "blood_group": "O+", "date_of_birth": "1990-05-01"})
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["role"] == "patient"
    assert data["preferred_language"] == "bn"
    assert "password" not in data and "hashed_password" not in data

    h = login(client, "9876543210")
    patient_profile = client.get(f"{API}/patients/me/profile", headers=h)
    assert patient_profile.status_code == 200, patient_profile.text
    assert patient_profile.json()["blood_group"] == "O+"
    me = client.get(f"{API}/auth/me", headers=h).json()
    assert me["full_name"] == "Rina Das"


def test_login_with_email(client):
    register_patient(client, email="Rina@Example.com")
    h = login(client, "rina@example.com")
    assert client.get(f"{API}/users/me", headers=h).status_code == 200


def test_duplicate_phone_rejected(client):
    assert register_patient(client).status_code == 201
    assert register_patient(client).status_code == 409


def test_validation_errors(client):
    assert register_patient(client, phone="123").status_code == 422
    assert register_patient(client, phone="9876500000", lang="xx").status_code == 422
    r = client.post(f"{API}/auth/register/patient",
                    json={"full_name": "A B", "phone": "9876500001", "password": "short"})
    assert r.status_code == 422


def test_wrong_password_and_no_token(client):
    register_patient(client)
    r = client.post(f"{API}/auth/login", data={"username": "9876543210", "password": "nope-nope"})
    assert r.status_code == 401
    assert client.get(f"{API}/users/me").status_code == 401


def test_language_preference(client):
    register_patient(client)
    h = login(client, "9876543210")
    r = client.put(f"{API}/users/me/language", json={"preferred_language": "hi"}, headers=h)
    assert r.status_code == 200 and r.json()["preferred_language"] == "hi"
    assert client.put(f"{API}/users/me/language", json={"preferred_language": "zz"}, headers=h).status_code == 422
    assert any(l["code"] == "bn" for l in client.get(f"{API}/languages").json())


def test_profile_update(client):
    register_patient(client)
    h = login(client, "9876543210")
    r = client.put(f"{API}/patients/me/profile",
                   json={"village": "Shrirampur", "district": "Hooghly", "state": "West Bengal",
                         "caregiver_name": "Mita", "caregiver_phone": "9000011111"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["district"] == "Hooghly"
    assert client.get(f"{API}/patients/me/profile", headers=h).json()["caregiver_name"] == "Mita"


def test_worker_registration_and_admin_verification(client):
    r = register_worker(client)
    assert r.status_code == 200, r.text
    assert r.json()["worker_profile"]["is_verified"] is False
    assert r.json()["worker_profile"]["languages_spoken"] == ["bn", "hi"]
    worker_id = r.json()["id"]

    admin = login(client, "9000000000", "AdminPass123")

    def listed_worker():
        response = client.get(f"{API}/admin/users", headers=admin)
        assert response.status_code == 200, response.text
        rows = response.json()
        assert all(row["is_verified"] is None for row in rows if row["role"] != "healthcare_worker")
        return next(row for row in rows if row["id"] == worker_id)

    assert listed_worker()["is_verified"] is False
    v = client.patch(f"{API}/admin/workers/{worker_id}/verify", headers=admin)
    assert v.status_code == 200 and v.json()["is_verified"] is True
    assert listed_worker()["is_verified"] is True
    assert client.get(f"{API}/admin/stats", headers=admin).json()["users"]["healthcare_workers"] == 1

    # non-admin cannot use admin endpoints
    wh = login(client, "9123456780")
    assert client.get(f"{API}/admin/stats", headers=wh).status_code == 403
    assert client.patch(f"{API}/admin/workers/{worker_id}/verify", headers=wh).status_code == 403
    assert listed_worker()["is_verified"] is True


def test_admin_worker_records_and_permission_editing(client):
    worker = register_worker(client)
    assert worker.status_code == 200, worker.text
    worker_id = worker.json()["id"]
    other_worker = register_worker(client, phone="9123456781", name="Second Worker")
    assert other_worker.status_code == 200, other_worker.text
    patient = register_patient(client)
    assert patient.status_code == 201, patient.text
    patient_id = patient.json()["id"]
    admin = login(client, "9000000000", "AdminPass123")
    path = f"{API}/admin/workers/{worker_id}/records"
    response = client.get(path, headers=admin)
    assert response.status_code == 200, response.text
    records = response.json()
    assert records["worker"]["id"] == worker_id
    assert records["worker"]["worker_profile"]["facility_name"] == "Serampore PHC"
    assert records["worker"]["worker_profile"]["is_verified"] is False
    assert [p["id"] for p in records["patients"]] == [patient_id]
    assert client.get(f"{API}/admin/workers/{other_worker.json()['id']}/records", headers=admin).json()["patients"] == []
    assert records["can_edit_permissions"] is True
    assert "view_assigned_patients" in records["permissions"]
    assert "manage_users" not in records["permissions"]
    assert "hashed_password" not in records["worker"]
    assert "password_hash_preview" not in records["worker"]

    selected = ["view_own_records", "view_assigned_patients"]
    update = f"{API}/admin/users/{worker_id}/permissions"
    assert client.put(update, headers=admin, json={"permissions": selected}).status_code == 200
    assert client.get(path, headers=admin).json()["permissions"] == sorted(selected)
    assert client.put(update, headers=admin, json={"permissions": []}).status_code == 200
    assert client.get(path, headers=admin).json()["permissions"] == []
    assert client.put(update, headers=admin, json={"permissions": ["unknown"]}).status_code == 400
    assert client.get(path, headers=admin).json()["permissions"] == []
    assert client.get(f"{API}/admin/workers/{patient_id}/records", headers=admin).status_code == 404

    worker_headers = login(client, "9123456780")
    assert client.get(path, headers=worker_headers).status_code == 403
    assert client.put(update, headers=worker_headers, json={"permissions": selected}).status_code == 403

    restricted = client.post(f"{API}/admin/accounts", headers=admin, json={
        "full_name": "Restricted Admin", "phone": "9123456782", "password": "Passw0rd!",
        "role": "admin", "permissions": ["view_reports"]
    })
    assert restricted.status_code == 201, restricted.text
    restricted_headers = login(client, "9123456782")
    restricted_records = client.get(path, headers=restricted_headers).json()
    assert restricted_records["can_edit_permissions"] is False
    assert restricted_records["permissions"] is None
    assert client.put(update, headers=restricted_headers, json={"permissions": selected}).status_code == 403


# ---------- prescriptions & access control ----------
def _rx_body(**extra):
    return {
        "doctor_name": "Dr. Sen",
        "diagnosis": "Fever",
        "items": [
            {"medicine_name": "Paracetamol", "dosage": "500 mg", "frequency": "3 times a day",
             "duration_days": 5, "timing": "after food"},
            {"medicine_name": "ORS", "frequency": "as needed"},
        ],
        **extra,
    }


def test_prescription_crud_for_patient(client):
    register_patient(client)
    h = login(client, "9876543210")
    r = client.post(f"{API}/prescriptions", json=_rx_body(), headers=h)
    assert r.status_code == 201, r.text
    rx = r.json()
    assert len(rx["items"]) == 2

    assert len(client.get(f"{API}/prescriptions", headers=h).json()) == 1

    u = client.put(f"{API}/prescriptions/{rx['id']}",
                   json={"notes": "Rest", "items": [{"medicine_name": "Cetirizine"}]}, headers=h)
    assert u.status_code == 200
    assert [i["medicine_name"] for i in u.json()["items"]] == ["Cetirizine"]
    assert u.json()["diagnosis"] == "Fever"  # untouched

    assert client.delete(f"{API}/prescriptions/{rx['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/prescriptions/{rx['id']}", headers=h).status_code == 404


def test_patients_cannot_see_each_others_records(client):
    a = register_patient(client, phone="9876543210").json()
    register_patient(client, phone="9876543211", name="Other Patient")
    ha, hb = login(client, "9876543210"), login(client, "9876543211")
    rx = client.post(f"{API}/prescriptions", json=_rx_body(), headers=ha).json()

    assert client.get(f"{API}/prescriptions/{rx['id']}", headers=hb).status_code == 403
    assert client.get(f"{API}/prescriptions", params={"patient_id": a["id"]}, headers=hb).status_code == 403
    assert client.get(f"{API}/patients/{a['id']}", headers=hb).status_code == 403


def test_worker_access_requires_assignment(client):
    p = register_patient(client).json()
    register_worker(client, phone="9123456781", name="Unassigned Worker")
    hw = login(client, "9123456780")
    hw_unassigned = login(client, "9123456781")
    hp = login(client, "9876543210")

    # The patient is assigned to the fixture worker, not this second worker.
    body = _rx_body(patient_id=p["id"])
    assert client.post(f"{API}/prescriptions", json=body, headers=hw_unassigned).status_code == 403
    assert client.post(f"{API}/workers/me/patients/{p['id']}", headers=hw_unassigned).status_code == 201
    assert client.post(f"{API}/workers/me/patients/{p['id']}", headers=hw_unassigned).status_code == 409
    r = client.post(f"{API}/prescriptions", json=body, headers=hw_unassigned)
    assert r.status_code == 201, r.text
    assert r.json()["patient_id"] == p["id"]

    # patient sees what the worker recorded
    assert len(client.get(f"{API}/prescriptions", headers=hp).json()) == 1
    assert [x["id"] for x in client.get(f"{API}/workers/me/patients", headers=hw_unassigned).json()] == [p["id"]]

    # worker must name the patient
    assert client.post(f"{API}/prescriptions", json=_rx_body(), headers=hw_unassigned).status_code == 400

    # un-assign removes access
    assert client.delete(f"{API}/workers/me/patients/{p['id']}", headers=hw_unassigned).status_code == 204
    assert client.get(f"{API}/prescriptions", params={"patient_id": p["id"]}, headers=hw_unassigned).status_code == 403


# ---------- discharge summaries & reports ----------
def test_discharge_summary(client):
    register_patient(client)
    h = login(client, "9876543210")
    body = {"hospital_name": "District Hospital", "admission_date": "2026-10-01", "discharge_date": "2026-10-05",
            "diagnosis": "Typhoid", "follow_up_instructions": "Review in 1 week", "follow_up_date": "2026-10-12"}
    r = client.post(f"{API}/discharge-summaries", json=body, headers=h)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert client.get(f"{API}/discharge-summaries/{sid}", headers=h).json()["diagnosis"] == "Typhoid"

    bad = {**body, "discharge_date": "2026-09-01"}
    assert client.post(f"{API}/discharge-summaries", json=bad, headers=h).status_code == 422

    assert client.put(f"{API}/discharge-summaries/{sid}", json={"discharge_date": "2026-09-01"},
                      headers=h).status_code == 422


def test_medical_reports(client):
    register_patient(client)
    h = login(client, "9876543210")
    for t, title in (("Blood Test", "CBC"), ("X-Ray", "Chest X-Ray")):
        assert client.post(f"{API}/medical-reports", json={"report_type": t, "title": title}, headers=h).status_code == 201
    assert len(client.get(f"{API}/medical-reports", headers=h).json()) == 2
    only = client.get(f"{API}/medical-reports", params={"report_type": "x-ray"}, headers=h).json()
    assert len(only) == 1 and only[0]["title"] == "Chest X-Ray"


# ---------- documents ----------
def test_document_upload_download_delete(client):
    register_patient(client)
    h = login(client, "9876543210")

    r = client.post(f"{API}/documents", headers=h, data={"document_type": "prescription", "description": "Scan"},
                    files={"file": ("rx.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["size_bytes"] == len(PDF) and "stored_filename" not in doc

    # The binary file is persisted in PostgreSQL/SQLite, not just on local disk.
    from app.database import SessionLocal
    from app.models import Document
    with SessionLocal() as db:
        stored = db.get(Document, doc["id"])
        assert stored is not None and stored.file_data == PDF

    d = client.get(f"{API}/documents/{doc['id']}/download", headers=h)
    assert d.status_code == 200 and d.content == PDF

    # link the document to a prescription, then delete the document
    rx = client.post(f"{API}/prescriptions", json=_rx_body(document_id=doc["id"]), headers=h).json()
    assert rx["document_id"] == doc["id"]
    assert client.delete(f"{API}/documents/{doc['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/prescriptions/{rx['id']}", headers=h).json()["document_id"] is None
    assert client.get(f"{API}/documents/{doc['id']}", headers=h).status_code == 404
    with SessionLocal() as db:
        assert db.get(Document, doc["id"]) is None


def test_document_upload_rules(client):
    register_patient(client, phone="9876543210")
    register_patient(client, phone="9876543211", name="Other")
    h, ho = login(client, "9876543210"), login(client, "9876543211")

    bad_ext = client.post(f"{API}/documents", headers=h, files={"file": ("virus.exe", b"MZ....", "application/octet-stream")})
    assert bad_ext.status_code == 400
    fake_pdf = client.post(f"{API}/documents", headers=h, files={"file": ("fake.pdf", b"not a pdf at all", "application/pdf")})
    assert fake_pdf.status_code == 400
    empty = client.post(f"{API}/documents", headers=h, files={"file": ("e.pdf", b"", "application/pdf")})
    assert empty.status_code == 400

    doc = client.post(f"{API}/documents", headers=h, files={"file": ("a.pdf", PDF, "application/pdf")}).json()
    assert client.get(f"{API}/documents/{doc['id']}/download", headers=ho).status_code == 403

    # cannot link someone else's document to my prescription
    r = client.post(f"{API}/prescriptions", json=_rx_body(document_id=doc["id"]), headers=ho)
    assert r.status_code == 400


def test_staff_document_upload_audit_is_visible_to_patient(client):
    register_patient(client, phone="9876543240", name="Audit Patient")
    admin = login(client, "9000000000", "AdminPass123")
    patient = client.get(f"{API}/admin/users?role=patient", headers=admin).json()
    patient_id = next(x["id"] for x in patient if x["phone"] == "9876543240")

    # Staff uploads must include a purpose so the patient can understand why it was added.
    missing_purpose = client.post(
        f"{API}/documents", headers=admin, data={"patient_id": patient_id, "document_type": "medical_report"},
        files={"file": ("cbc.pdf", PDF, "application/pdf")},
    )
    assert missing_purpose.status_code == 422

    uploaded = client.post(
        f"{API}/documents", headers=admin,
        data={"patient_id": patient_id, "document_type": "medical_report",
              "description": "To review the patient's haemoglobin level."},
        files={"file": ("cbc.pdf", PDF, "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    metadata = uploaded.json()
    admin_name = client.get(f"{API}/users/me", headers=admin).json()["full_name"]
    assert metadata["uploaded_by_name"] == admin_name
    assert metadata["uploaded_by_role"] == "admin"
    assert metadata["description"] == "To review the patient's haemoglobin level."
    assert metadata["created_at"]

    patient_headers = login(client, "9876543240")
    patient_view = client.get(f"{API}/documents", headers=patient_headers)
    assert patient_view.status_code == 200
    visible = patient_view.json()[0]
    assert visible["id"] == metadata["id"]
    assert visible["uploaded_by_name"] == admin_name
    assert visible["description"] == "To review the patient's haemoglobin level."

    # A healthcare worker can upload for a patient assigned to them, and their
    # name, role, time and purpose are exposed in the same patient-visible audit.
    register_worker(client, phone="9123456781", name="Assigned Worker")
    worker = login(client, "9123456781")
    created = client.post(f"{API}/workers/me/patients", headers=worker, json={
        "full_name": "Worker Patient", "phone": "9876543241",
        "password": "Passw0rd!", "preferred_language": "en",
    })
    assert created.status_code == 201, created.text
    worker_patient_id = created.json()["id"]
    worker_upload = client.post(
        f"{API}/documents", headers=worker,
        data={"patient_id": worker_patient_id, "document_type": "other",
              "description": "To provide the patient with the clinic's care instructions."},
        files={"file": ("care.pdf", PDF, "application/pdf")},
    )
    assert worker_upload.status_code == 201, worker_upload.text
    assert worker_upload.json()["uploaded_by_name"] == "Assigned Worker"
    assert worker_upload.json()["uploaded_by_role"] == "healthcare_worker"
    assert worker_upload.json()["created_at"]


# ---------- history ----------
def test_history_and_timeline(client):
    register_patient(client)
    h = login(client, "9876543210")
    e = client.post(f"{API}/history/entries",
                    json={"entry_type": "allergy", "title": "Penicillin allergy", "event_date": "2020-01-01"}, headers=h)
    assert e.status_code == 201, e.text
    client.post(f"{API}/prescriptions", json=_rx_body(prescribed_date="2026-10-01"), headers=h)
    client.post(f"{API}/medical-reports", json={"report_type": "Blood Test", "title": "CBC", "report_date": "2026-10-02"}, headers=h)

    tl = client.get(f"{API}/history/timeline", headers=h).json()
    kinds = [i["kind"] for i in tl]
    assert set(kinds) == {"history", "prescription", "medical_report"}
    assert kinds[-1] == "history"  # oldest last
    assert tl[0]["date"] >= tl[1]["date"]

    assert client.get(f"{API}/history/entries", params={"entry_type": "allergy"}, headers=h).json()[0]["title"] == "Penicillin allergy"
    assert client.post(f"{API}/history/entries", json={"entry_type": "bogus", "title": "x"}, headers=h).status_code == 422


# ---------- content repository ----------
def test_content_repository(client):
    register_patient(client)
    register_worker(client)
    hp, hw = login(client, "9876543210"), login(client, "9123456780")
    admin = login(client, "9000000000", "AdminPass123")

    body = {"title": "Handwashing basics", "body": "Wash hands with soap for 20 seconds.",
            "category": "preventive", "language": "en", "tags": ["hygiene", "prevention"]}
    # patients cannot publish content
    assert client.post(f"{API}/content", json=body, headers=hp).status_code == 403
    r = client.post(f"{API}/content", json=body, headers=hw)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert r.json()["tags"] == ["hygiene", "prevention"]

    client.post(f"{API}/content", json={**body, "title": "হাত ধোয়া", "language": "bn", "is_published": False}, headers=hw)

    # patients only see published items; filters work
    assert len(client.get(f"{API}/content", headers=hp).json()) == 1
    assert len(client.get(f"{API}/content", headers=hw).json()) == 2
    assert len(client.get(f"{API}/content", params={"language": "bn"}, headers=hw).json()) == 1
    assert len(client.get(f"{API}/content", params={"q": "soap", "category": "preventive"}, headers=hp).json()) == 1

    # only author/admin may edit
    register_worker(client, phone="9123456781", name="Other Worker")
    other = login(client, "9123456781")
    assert client.put(f"{API}/content/{cid}", json={"title": "Hacked"}, headers=other).status_code == 403
    assert client.put(f"{API}/content/{cid}", json={"title": "Handwashing 101"}, headers=admin).json()["title"] == "Handwashing 101"
    assert client.delete(f"{API}/content/{cid}", headers=hw).status_code == 204


def test_health_endpoint(client):
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert isinstance(health["database_configured"], bool)


# ---------- Milestone 3: medication reminders and emergency information ----------
def test_medication_reminders_and_dose_log(client):
    register_patient(client, profile={"caregiver_name": "Mita", "caregiver_phone": "9000011111",
                                      "emergency_contact_name": "Mita", "emergency_contact_phone": "9000011111",
                                      "blood_group": "O+", "allergies": "Penicillin"})
    h = login(client, "9876543210")
    payload = {
        "medicine_name": "Paracetamol",
        "dosage": "500 mg",
        "instructions": "Use only as written on the prescription",
        "reminder_time": "08:30",
        "days_of_week": [0, 1, 2, 3, 4, 5, 6],
        "start_date": "2026-12-01",
        "timezone_name": "Asia/Kolkata",
        "caregiver_alert_enabled": True,
    }
    created = client.post(f"{API}/reminders", json=payload, headers=h)
    assert created.status_code == 201, created.text
    reminder = created.json()
    assert reminder["medicine_name"] == "Paracetamol"
    assert reminder["days_of_week"] == [0, 1, 2, 3, 4, 5, 6]
    assert client.get(f"{API}/reminders", headers=h).json()[0]["id"] == reminder["id"]

    log = client.post(f"{API}/reminders/{reminder['id']}/logs",
                      json={"scheduled_for": "2026-12-07T08:30:00+05:30", "status": "taken"}, headers=h)
    assert log.status_code == 201, log.text
    assert log.json()["status"] == "taken"
    assert len(client.get(f"{API}/reminders/{reminder['id']}/logs", headers=h).json()) == 1

    assert client.put(f"{API}/reminders/{reminder['id']}", json={"is_active": False}, headers=h).json()["is_active"] is False
    assert client.delete(f"{API}/reminders/{reminder['id']}", headers=h).status_code == 204


def test_reminders_require_caregiver_contact_and_enforce_patient_access(client):
    register_patient(client)
    register_patient(client, phone="9876543211", name="Other Patient")
    h = login(client, "9876543210")
    other = login(client, "9876543211")
    payload = {"medicine_name": "Test medicine", "reminder_time": "09:00", "start_date": "2026-12-01",
               "caregiver_alert_enabled": True}
    assert client.post(f"{API}/reminders", json=payload, headers=h).status_code == 422
    payload["caregiver_alert_enabled"] = False
    made = client.post(f"{API}/reminders", json=payload, headers=h)
    assert made.status_code == 201, made.text
    assert client.get(f"{API}/reminders?patient_id={made.json()['patient_id']}", headers=other).status_code == 403


def test_due_reminders_notify_once_and_mark_overdue_as_missed(client):
    from datetime import datetime, timedelta, timezone

    register_patient(client)
    h = login(client, "9876543210")
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()
    weekday = now.weekday()

    due_time = (now - timedelta(minutes=2)).strftime("%H:%M")
    due = client.post(f"{API}/reminders", json={
        "medicine_name": "Due medicine", "reminder_time": due_time,
        "days_of_week": [weekday], "start_date": today, "timezone_name": "UTC"
    }, headers=h)
    assert due.status_code == 201, due.text
    first = client.get(f"{API}/reminders/due", headers=h)
    assert first.status_code == 200, first.text
    assert any(x["reminder_id"] == due.json()["id"] and x["status"] == "due" for x in first.json())
    second = client.get(f"{API}/reminders/due", headers=h)
    assert second.status_code == 200
    assert not any(x["reminder_id"] == due.json()["id"] for x in second.json())

    missed_time = (now - timedelta(minutes=65)).strftime("%H:%M")
    missed = client.post(f"{API}/reminders", json={
        "medicine_name": "Overdue medicine", "reminder_time": missed_time,
        "days_of_week": [weekday], "start_date": today, "timezone_name": "UTC"
    }, headers=h)
    assert missed.status_code == 201, missed.text
    overdue = client.get(f"{API}/reminders/due", headers=h)
    assert overdue.status_code == 200, overdue.text
    assert any(x["reminder_id"] == missed.json()["id"] and x["status"] == "missed" for x in overdue.json())
    logs = client.get(f"{API}/reminders/{missed.json()['id']}/logs", headers=h)
    assert logs.status_code == 200
    assert any(x["status"] == "missed" for x in logs.json())


def test_emergency_information_returns_only_saved_profile_details(client):
    register_patient(client, profile={"blood_group": "O+", "allergies": "Penicillin",
                                      "emergency_contact_name": "Mita", "emergency_contact_phone": "9000011111"})
    h = login(client, "9876543210")
    result = client.get(f"{API}/reminders/emergency", headers=h)
    assert result.status_code == 200, result.text
    assert result.json()["blood_group"] == "O+"
    assert result.json()["emergency_contact_name"] == "Mita"


def test_reminder_scheduler_endpoint_is_protected(client, monkeypatch):
    from app.config import settings

    register_patient(client)
    original = settings.REMINDER_CRON_SECRET
    try:
        settings.REMINDER_CRON_SECRET = None
        assert client.get(f"{API}/reminders/cron").status_code == 503
        settings.REMINDER_CRON_SECRET = "test-cron-secret"
        assert client.get(f"{API}/reminders/cron").status_code == 401
        assert client.get(f"{API}/reminders/cron",
                          headers={"Authorization": "Bearer wrong"}).status_code == 401
        response = client.get(f"{API}/reminders/cron",
                              headers={"Authorization": "Bearer test-cron-secret"})
        assert response.status_code == 200, response.text
        assert response.json()["patients_checked"] == 0
    finally:
        settings.REMINDER_CRON_SECRET = original


def test_push_subscription_is_disabled_until_vapid_is_configured(client, monkeypatch):
    from app.config import settings

    register_patient(client)
    h = login(client, "9876543210")
    original_public, original_private = settings.VAPID_PUBLIC_KEY, settings.VAPID_PRIVATE_KEY
    try:
        settings.VAPID_PUBLIC_KEY = None
        settings.VAPID_PRIVATE_KEY = None
        config = client.get(f"{API}/reminders/push/public-key", headers=h)
        assert config.status_code == 200
        assert config.json() == {"enabled": False, "public_key": None}
        response = client.post(f"{API}/reminders/push/subscriptions", headers=h, json={
            "endpoint": "https://push.example.test/subscription/12345678901234567890",
            "p256dh": "0123456789abcdef", "auth": "12345678"
        })
        assert response.status_code == 503
    finally:
        settings.VAPID_PUBLIC_KEY, settings.VAPID_PRIVATE_KEY = original_public, original_private


def test_personalized_recommendations_use_patient_dose_history(client):
    from datetime import datetime, timedelta, timezone
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    register_patient(client)
    h = login(client, "9876543210")
    initial = client.get(f"{API}/ai/recommendations", headers=h)
    assert initial.status_code == 200, initial.text
    assert initial.json()["recommendations"] == []

    reminder = client.post(f"{API}/reminders", headers=h, json={
        "medicine_name": "Paracetamol", "reminder_time": "08:30",
        "start_date": (yesterday - timedelta(days=1)).date().isoformat(), "timezone_name": "UTC"
    })
    assert reminder.status_code == 201, reminder.text
    logged = client.post(f"{API}/reminders/{reminder.json()['id']}/logs", headers=h, json={
        "scheduled_for": yesterday.replace(hour=8, minute=30, second=0, microsecond=0).isoformat(), "status": "missed"
    })
    assert logged.status_code == 201, logged.text
    follow_up = client.get(f"{API}/ai/recommendations", headers=h)
    assert follow_up.status_code == 200, follow_up.text
    assert follow_up.json()["recommendations"][0]["type"] == "medication_follow_up"
    assert "missed" in follow_up.json()["recommendations"][0]["description"].lower()


def test_active_reminders_alone_do_not_show_follow_up(client):
    from datetime import date, timedelta
    register_patient(client)
    h = login(client, "9876543210")
    reminder = client.post(f"{API}/reminders", headers=h, json={
        "medicine_name": "Example medicine", "reminder_time": "08:30",
        "start_date": (date.today() + timedelta(days=1)).isoformat(), "timezone_name": "UTC"
    })
    assert reminder.status_code == 201, reminder.text
    response = client.get(f"{API}/ai/recommendations", headers=h)
    assert response.status_code == 200, response.text
    assert response.json()["medication_summary"]["active_reminders"] == 1
    assert response.json()["recommendations"] == []


def test_google_maps_config_only_exposes_dedicated_key(client, monkeypatch):
    from app.config import settings
    register_patient(client)
    h = login(client, "9876543210")
    monkeypatch.setattr(settings, "GOOGLE_MAPS_EMBED_API_KEY", None)
    url = f"{API}/facilities/map-config"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=h).json() == {"embed_enabled": False, "embed_key": None}
    monkeypatch.setattr(settings, "GOOGLE_MAPS_EMBED_API_KEY", "test-embed-key")
    assert client.get(url, headers=h).json() == {"embed_enabled": True, "embed_key": "test-embed-key"}


def test_follow_up_hides_generic_content_and_placeholder_profile_data(client):
    register_patient(client, profile={"allergies": "No known allergies", "chronic_conditions": "None"})
    h = login(client, "9876543210")
    admin = login(client, "9000000000", "AdminPass123")
    for title, tag in [("Handwashing basics", "hygiene"), ("Diabetes education", "diabetes")]:
        result = client.post(f"{API}/content", headers=admin, json={
            "title": title, "body": "General educational material.", "category": "preventive",
            "language": "en", "tags": [tag],
        })
        assert result.status_code == 201, result.text
    def suggestions():
        return client.get(f"{API}/ai/recommendations", headers=h).json()["recommendations"]
    assert suggestions() == []
    assert client.put(f"{API}/patients/me/profile", headers=h, json={"allergies": "Penicillin", "chronic_conditions": "Diabetes"}).status_code == 200
    items = suggestions()
    assert any(item["type"] == "profile_safety" for item in items)
    assert any(item["title"] == "Diabetes education" for item in items)
    assert all(item["title"] != "Handwashing basics" for item in items)


def test_recording_same_dose_occurrence_updates_existing_log(client):
    register_patient(client)
    h = login(client, "9876543210")
    reminder = client.post(f"{API}/reminders", headers=h, json={
        "medicine_name": "Paracetamol", "reminder_time": "08:30",
        "start_date": "2026-12-01", "timezone_name": "UTC"
    }).json()
    occurrence = "2026-12-09T08:30:00+00:00"
    first = client.post(f"{API}/reminders/{reminder['id']}/logs", headers=h, json={
        "scheduled_for": occurrence, "status": "taken"
    })
    second = client.post(f"{API}/reminders/{reminder['id']}/logs", headers=h, json={
        "scheduled_for": occurrence, "status": "skipped", "note": "Corrected by patient"
    })
    assert first.status_code == 201 and second.status_code == 201
    logs = client.get(f"{API}/reminders/{reminder['id']}/logs", headers=h).json()
    assert len(logs) == 1
    assert logs[0]["status"] == "skipped"
    assert logs[0]["note"] == "Corrected by patient"


def test_staff_managed_facility_directory_and_distance_search(client):
    register_worker(client)
    worker = login(client, "9123456780")
    payload = {
        "name": "Serampore Primary Health Centre",
        "facility_type": "phc",
        "phone": "9000012345",
        "emergency_phone": "9000012346",
        "district": "Hooghly",
        "state": "West Bengal",
        "village": "Serampore",
        "address": "Main Road",
        "services": "Outpatient and maternal health",
        "opening_hours": "24 hours",
        "latitude": 22.75,
        "longitude": 88.34,
    }
    created = client.post(f"{API}/facilities", headers=worker, json=payload)
    assert created.status_code == 201, created.text
    facility_id = created.json()["id"]

    register_patient(client)
    patient = login(client, "9876543210")
    listed = client.get(f"{API}/facilities?district=Hooghly&state=West%20Bengal", headers=patient)
    assert listed.status_code == 200 and len(listed.json()) == 1
    assert listed.json()[0]["name"] == payload["name"]

    nearby = client.get(f"{API}/facilities?latitude=22.75&longitude=88.34&radius_km=10", headers=patient)
    assert nearby.status_code == 200 and nearby.json()[0]["distance_km"] == 0.0

    changed = client.put(f"{API}/facilities/{facility_id}", headers=worker,
                         json={"opening_hours": "08:00–16:00"})
    assert changed.status_code == 200
    assert changed.json()["opening_hours"] == "08:00–16:00"
    assert client.delete(f"{API}/facilities/{facility_id}", headers=worker).status_code == 204
    assert client.get(f"{API}/facilities", headers=patient).json() == []


def test_patients_cannot_create_facility_directory_entries(client):
    register_patient(client)
    patient = login(client, "9876543210")
    response = client.post(f"{API}/facilities", headers=patient, json={
        "name": "Unverified Clinic", "facility_type": "clinic"
    })
    assert response.status_code == 403
