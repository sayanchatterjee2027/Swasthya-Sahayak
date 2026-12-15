from datetime import datetime, timedelta, timezone

from .conftest import API, login, register_patient, register_worker


def publish_doctor(client, admin, start, name="Dr. Test"):
    url = f"{API}/appointments/doctors"
    data = {"name": name, "specialty": "General medicine", "facility_name": "Test Clinic",
            "qualification": "Test qualification", "address": "Test locality"}
    result = client.post(url, headers=admin, json=data)
    assert result.status_code == 201, result.text
    doctor = result.json()
    response = client.post(f"{url}/{doctor['id']}/slots", headers=admin, json={
        "starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat(),
        "duration_minutes": 30
    })
    assert response.status_code == 201, response.text
    return doctor, response.json()


def test_patient_appointment_lifecycle_and_access(client):
    patient = register_patient(client)
    assert patient.status_code == 201, patient.text
    other_patient = register_patient(client, phone="9876543211", name="Other Patient")
    assert other_patient.status_code == 201, other_patient.text
    other_worker = register_worker(client, phone="9123456781", name="Other Worker")
    assert other_worker.status_code == 200, other_worker.text
    h = login(client, "9876543210")
    other = login(client, "9876543211")
    admin = login(client, "9000000000", "AdminPass123")
    worker = login(client, "9123456780")
    outsider = login(client, "9123456781")
    now = datetime.now(timezone.utc)
    start = now + timedelta(days=2)
    doctor, slots = publish_doctor(client, admin, start)
    body = {"slot_id": slots[0]["id"], "visit_reason": "Follow-up"}
    url = f"{API}/appointments"
    assert client.post(url, headers=h, json={"doctor_name": "Unlisted", "scheduled_at": start.isoformat()}).status_code == 422
    assert client.post(url, headers=h, json={"slot_id": 999999}).status_code == 404
    created = client.post(url, headers=h, json=body)
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["status"] == "requested"
    assert data["doctor_id"] == doctor["id"]
    assert data["doctor_name"] == doctor["name"]
    assert data["facility_name"] == doctor["facility_name"]
    assert data["slot_id"] == slots[0]["id"]
    assert data["patient_id"] == patient.json()["id"]
    item = f"{url}/{data['id']}"
    assert client.post(url, headers=h, json=body).status_code == 409
    assert client.post(url, headers=other, json=body).status_code == 409
    assert [slot["id"] for slot in client.get(f"{url}/doctors/{doctor['id']}/slots", headers=other).json()] == [slots[1]["id"]]
    # Visual booking can show occupied times, without exposing patient identities.
    display = client.get(f"{url}/doctors/{doctor['id']}/slots?include_booked=true", headers=other)
    assert display.status_code == 200, display.text
    assert [(item["id"], item["booked"]) for item in display.json()] == [(slots[0]["id"], True), (slots[1]["id"], False)]
    assert all(set(item) == {"id", "doctor_id", "starts_at", "ends_at", "booked"} for item in display.json())

    assert client.delete(f"{url}/doctors/{doctor['id']}/slots/{slots[0]['id']}", headers=admin).status_code == 409
    assert client.get(url, headers=other).json()["items"] == []
    assert client.get(url, headers=outsider).json()["items"] == []
    assert client.patch(item+"/cancel", headers=other).status_code == 403
    assert client.patch(item+"/status", headers=h, json={"status":"confirmed"}).status_code == 403
    assert client.get(url, headers=worker).json()["can_manage"] is False
    assert client.patch(item+"/status", headers=worker, json={"status":"confirmed"}).status_code == 403
    worker_id = client.get(f"{API}/auth/me", headers=worker).json()["id"]
    assert client.put(f"{API}/admin/users/{worker_id}/permissions", headers=admin, json={"permissions":["view_assigned_patients","manage_appointments"]}).status_code == 200
    assert client.get(url, headers=worker).json()["can_manage"] is True
    confirmed = client.patch(item+"/status", headers=worker, json={"status":"confirmed","staff_note":"Clinic confirmed."})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "confirmed"
    assert client.patch(item+"/status", headers=admin, json={"status":"completed"}).status_code == 409
    rescheduled = client.patch(item+"/reschedule", headers=h, json={"slot_id":slots[1]["id"]})
    assert rescheduled.status_code == 200, rescheduled.text
    assert rescheduled.json()["status"] == "requested"
    assert rescheduled.json()["previous_scheduled_at"] is not None
    assert rescheduled.json()["slot_id"] == slots[1]["id"]
    assert client.post(url, headers=other, json={"slot_id":slots[0]["id"]}).status_code == 201
    assert rescheduled.json()["staff_note"] is None
    assert client.patch(item+"/cancel", headers=h).json()["status"] == "cancelled"
    assert client.patch(item+"/reschedule", headers=h, json={"slot_id":slots[0]["id"]}).status_code == 409
    assert client.get(url, headers=h).json()["items"][0]["status"] == "cancelled"
    assert client.post(url, headers=h, json={"slot_id":slots[1]["id"]}).status_code == 201

def test_doctor_directory_permissions_and_timing(client):
    register_patient(client)
    admin = login(client, "9000000000", "AdminPass123")
    patient = login(client, "9876543210")
    worker = login(client, "9123456780")
    start = datetime.now(timezone.utc) + timedelta(days=3)
    doctor, slots = publish_doctor(client, admin, start)
    url = f"{API}/appointments/doctors"
    doctor_url = f"{url}/{doctor['id']}"
    payload = {"name": "Dr. Other", "specialty": "Dentistry", "facility_name": "Test Clinic"}
    assert client.post(url, headers=patient, json=payload).status_code == 403
    assert client.post(url, headers=worker, json=payload).status_code == 403
    assert client.get(doctor_url+"/slots?manage=true", headers=patient).status_code == 403
    assert client.get(url, headers=patient).json()["items"][0]["available_slots"] == 2
    assert client.post(doctor_url+"/slots", headers=admin, json={
        "starts_at": start.isoformat(), "ends_at": (start+timedelta(hours=1)).isoformat(),
        "duration_minutes": 30}).status_code == 409
    assert client.post(doctor_url+"/slots", headers=admin, json={
        "starts_at": start.isoformat(), "ends_at": (start+timedelta(minutes=17)).isoformat(),
        "duration_minutes": 30}).status_code == 422
    assert client.post(doctor_url+"/slots", headers=admin, json={
        "starts_at": (start-timedelta(days=9)).isoformat(), "ends_at": (start-timedelta(days=9)+timedelta(hours=1)).isoformat(),
        "duration_minutes": 30}).status_code == 422
    worker_id = client.get(f"{API}/auth/me", headers=worker).json()["id"]
    assert client.put(f"{API}/admin/users/{worker_id}/permissions", headers=admin, json={"permissions":["view_assigned_patients","manage_appointments"]}).status_code == 200
    assert client.put(doctor_url, headers=worker, json=payload).status_code == 403
    owned = client.post(url, headers=worker, json=payload)
    assert owned.status_code == 201, owned.text
    assert client.put(f"{url}/{owned.json()['id']}", headers=admin, json={**payload,"is_active":False}).status_code == 200
    assert len(client.get(url,headers=patient).json()["items"]) == 1
    assert client.delete(f"{doctor_url}/slots/{slots[1]['id']}",headers=admin).status_code == 204
    booked = client.post(f"{API}/appointments",headers=patient,json={"slot_id":slots[0]["id"]})
    assert booked.status_code == 201, booked.text
    declined = client.patch(f"{API}/appointments/{booked.json()['id']}/status",headers=admin,json={"status":"declined"})
    assert declined.status_code == 200
    assert client.post(f"{API}/appointments",headers=patient,json={"slot_id":slots[0]["id"]}).status_code == 201


def test_verified_worker_doctors_are_linked_automatically(client):
    register_patient(client)
    admin = login(client, "9000000000", "AdminPass123")
    patient = login(client, "9876543210")
    asha = login(client, "9123456780")
    asha_id = client.get(f"{API}/auth/me", headers=asha).json()["id"]
    assert client.patch(f"{API}/admin/workers/{asha_id}/verify", headers=admin).status_code == 200
    created = client.post(f"{API}/admin/accounts", headers=admin, json={
        "full_name": "Dr. Linked Worker", "phone": "9123456782", "email": "private@example.com",
        "password": "Passw0rd!", "role": "healthcare_worker", "worker_type": "doctor",
        "facility_name": "Worker Clinic", "permissions": ["manage_appointments", "view_assigned_patients"]
    })
    assert created.status_code == 201, created.text
    worker_id = created.json()["id"]
    admin_rows = client.get(f"{API}/admin/users", headers=admin).json()
    row = next(item for item in admin_rows if item["id"] == worker_id)
    assert row["role"] == "healthcare_worker" and row["worker_type"] == "doctor"
    assert all(item["worker_type"] is None for item in admin_rows if item["role"] != "healthcare_worker")
    worker = login(client, "9123456782")
    assert client.put(f"{API}/workers/me/profile", headers=worker, json={
        "registration_number": "MED-TEST", "district": "Hooghly", "state": "West Bengal", "languages_spoken": ["bn", "en"]
    }).status_code == 200
    url = f"{API}/appointments/doctors"
    assert client.get(url, headers=patient).json()["items"] == []
    verify = f"{API}/admin/workers/{worker_id}/verify"
    assert client.patch(verify, headers=admin).status_code == 200
    listed = client.get(url, headers=patient)
    assert listed.status_code == 200, listed.text
    doctor, = listed.json()["items"]
    assert doctor["name"] == "Dr. Linked Worker"
    assert doctor["facility_name"] == "Worker Clinic"
    assert doctor["registration_number"] == "MED-TEST"
    assert doctor["languages_spoken"] == ["bn", "en"]
    assert doctor["service_area"] == "Hooghly, West Bengal"
    assert doctor["linked_worker"] and doctor["worker_verified"]
    assert doctor["available_slots"] == 0
    assert "phone" not in doctor and "email" not in doctor and "worker_id" not in doctor
    assert client.get(url, headers=patient).json()["items"][0]["id"] == doctor["id"]
    assert client.get(url, headers=worker).json()["items"][0]["can_manage"]
    detail = f"{url}/{doctor['id']}"
    edit = client.put(detail, headers=admin, json={
        "name": "Incorrect override", "facility_name": "Incorrect", "registration_number": "Wrong",
        "specialty": "General medicine", "qualification": "MBBS", "address": "Clinic address"
    })
    assert edit.status_code == 200, edit.text
    assert edit.json()["name"] == doctor["name"]
    assert edit.json()["registration_number"] == "MED-TEST"
    assert edit.json()["specialty"] == "General medicine"
    assert client.put(f"{API}/workers/me/profile", headers=worker, json={"facility_name": "Updated Clinic"}).status_code == 200
    assert client.get(url, headers=patient).json()["items"][0]["facility_name"] == "Updated Clinic"
    start = datetime.now(timezone.utc) + timedelta(days=3)
    slots = client.post(detail+"/slots", headers=worker, json={
        "starts_at": start.isoformat(), "ends_at": (start+timedelta(hours=1)).isoformat(), "duration_minutes": 30
    })
    assert slots.status_code == 201, slots.text
    assert client.get(url, headers=patient).json()["items"][0]["available_slots"] == 2
    booked = client.post(f"{API}/appointments", headers=patient, json={"slot_id": slots.json()[0]["id"]})
    assert booked.status_code == 201, booked.text
    assert booked.json()["doctor_name"] == doctor["name"] and booked.json()["facility_name"] == "Updated Clinic"
    assert client.patch(verify+"?verified=false", headers=admin).status_code == 200
    assert client.get(url, headers=patient).json()["items"] == []
    assert client.get(detail+"/slots", headers=patient).json() == []
    assert client.post(f"{API}/appointments", headers=patient, json={"slot_id": slots.json()[1]["id"]}).status_code == 409
    assert client.patch(verify, headers=admin).status_code == 200
    assert client.get(url, headers=patient).json()["items"][0]["id"] == doctor["id"]
    assert client.post(url, headers=admin, json={
        "name": doctor["name"], "facility_name": "Updated Clinic", "specialty": "General medicine"
    }).status_code == 409
    assert client.patch(f"{API}/admin/users/{worker_id}/active?is_active=false", headers=admin).status_code == 200
    assert client.get(url, headers=patient).json()["items"] == []
    assert client.post(f"{API}/appointments", headers=patient, json={"slot_id": slots.json()[1]["id"]}).status_code == 409
    assert client.patch(f"{API}/admin/users/{worker_id}/active?is_active=true", headers=admin).status_code == 200
    assert client.get(url, headers=patient).json()["items"][0]["id"] == doctor["id"]
    # Reactivation restores availability, not the previously revoked device session.
    assert client.get(f"{API}/auth/me", headers=worker).status_code == 401
    worker = login(client, "9123456782")
    assert client.put(f"{API}/workers/me/profile", headers=worker, json={"worker_type": "nurse"}).json()["is_verified"] is False
    assert client.get(url, headers=patient).json()["items"] == []
    # An already-verified non-doctor cannot grant themselves doctor status.
    assert client.put(f"{API}/workers/me/profile", headers=asha, json={"worker_type": "doctor"}).json()["is_verified"] is False
    assert client.get(url, headers=patient).json()["items"] == []


def test_doctor_own_profile_permissions_and_schedule_without_patient_access(client):
    admin = login(client, "9000000000", "AdminPass123")
    assert register_patient(client).status_code == 201
    patient = login(client, "9876543210")
    account_url = f"{API}/admin/accounts"
    created = client.post(account_url, headers=admin, json={
        "full_name": "Dr. Own Schedule", "phone": "9123456783", "password": "Passw0rd!",
        "role": "healthcare_worker", "worker_type": "doctor", "facility_name": "Own Clinic",
        "permissions": ["manage_appointments"]
    })
    assert created.status_code == 201, created.text
    worker_id = created.json()["id"]
    doctor = login(client, "9123456783")
    permissions_url = f"{API}/users/me/permissions"
    account = client.get(f"{API}/users/me", headers=doctor)
    assert account.status_code == 200
    assert account.json()["worker_profile"]["worker_type"] == "doctor"
    assert client.get(permissions_url, headers=doctor).json() == {"permissions": ["manage_appointments"]}
    assert client.get(permissions_url, headers=patient).json()["permissions"] != ["manage_appointments"]
    assert client.put(permissions_url, headers=doctor, json={"permissions": ["manage_users"]}).status_code == 405
    directory = f"{API}/appointments/doctors"
    assert client.post(directory, headers=doctor, json={"name": "External doctor", "facility_name": "Test clinic", "specialty": "General medicine"}).status_code == 403
    mine = directory + "?mine=true"
    assert client.get(mine, headers=patient).status_code == 403
    assert client.get(mine, headers=doctor).json()["items"] == []
    assert client.get(f"{API}/appointments", headers=doctor).status_code == 403
    assert client.patch(f"{API}/admin/workers/{worker_id}/verify", headers=admin).status_code == 200
    start = datetime.now(timezone.utc) + timedelta(days=4)
    external, _ = publish_doctor(client, admin, start, name="Dr. External")
    result = client.get(mine, headers=doctor)
    assert result.status_code == 200, result.text
    own, = result.json()["items"]
    assert own["name"] == "Dr. Own Schedule" and own["can_manage"] is True
    assert own["id"] != external["id"]
    availability = {"starts_at": start.isoformat(), "ends_at": (start+timedelta(hours=1)).isoformat(),
                    "duration_minutes": 30}
    assert client.post(f"{directory}/{external['id']}/slots", headers=doctor, json=availability).status_code == 403
    own_slots = f"{directory}/{own['id']}/slots"
    published = client.post(own_slots, headers=doctor, json=availability)
    assert published.status_code == 201, published.text
    slots = published.json()
    assert len(slots) == 2
    assert len(client.get(own_slots, headers=patient).json()) == 2
    assert client.put(f"{API}/admin/users/{worker_id}/permissions", headers=admin, json={"permissions": []}).status_code == 200
    assert client.get(permissions_url, headers=doctor).json() == {"permissions": []}
    assert client.get(mine, headers=doctor).json()["items"][0]["can_manage"] is False
    assert client.get(own_slots+"?manage=true", headers=doctor).status_code == 403
    assert client.delete(f"{own_slots}/{slots[0]['id']}", headers=doctor).status_code == 403
    assert client.post(own_slots, headers=doctor, json=availability).status_code == 403
    assert client.put(f"{API}/admin/users/{worker_id}/permissions", headers=admin,
                      json={"permissions": ["manage_appointments"]}).status_code == 200
    assert client.delete(f"{own_slots}/{slots[0]['id']}", headers=doctor).status_code == 204
