from datetime import datetime, timedelta, timezone

from .conftest import API, login, register_patient, register_worker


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
    body = {"doctor_name": "Dr. Test", "facility_name": "Test Clinic", "scheduled_at": start.isoformat(), "visit_reason": "Follow-up"}
    url = f"{API}/appointments"
    assert client.post(url, headers=h, json={**body, "scheduled_at": (now-timedelta(days=1)).isoformat()}).status_code == 422
    assert client.post(url, headers=h, json={**body, "scheduled_at": "2099-01-01T10:00:00"}).status_code == 422
    created = client.post(url, headers=h, json=body)
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["status"] == "requested"
    assert data["patient_id"] == patient.json()["id"]
    item = f"{url}/{data['id']}"
    assert client.post(url, headers=h, json=body).status_code == 409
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
    rescheduled = client.patch(item+"/reschedule", headers=h, json={"scheduled_at":(start+timedelta(days=1)).isoformat()})
    assert rescheduled.status_code == 200, rescheduled.text
    assert rescheduled.json()["status"] == "requested"
    assert rescheduled.json()["previous_scheduled_at"] is not None
    assert rescheduled.json()["staff_note"] is None
    assert client.patch(item+"/cancel", headers=h).json()["status"] == "cancelled"
    assert client.patch(item+"/reschedule", headers=h, json={"scheduled_at":start.isoformat()}).status_code == 409
    assert client.get(url, headers=h).json()["items"][0]["status"] == "cancelled"
    assert client.post(url, headers=h, json=body).status_code == 201
