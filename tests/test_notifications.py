from datetime import timedelta

from app.database import SessionLocal
from app.models import PortalNotification, utcnow
from tests.conftest import API, login, register_patient, register_worker
from tests.test_api import _rx_body


def test_notification_inbox_read_expiry_and_assignment_scope(client):
    patient = register_patient(client).json()
    patient_id = patient["id"]
    p = login(client, "9876543210")
    w = login(client, "9123456780")
    admin = login(client, "9000000000", "AdminPass123")
    other = register_worker(client, "9123456781", "Another worker").json()
    outsider = login(client, "9123456781")
    url = f"{API}/notifications"

    record = client.post(f"{API}/prescriptions", headers=admin, json=_rx_body(patient_id=patient_id))
    assert record.status_code == 201, record.text
    p_alert = next(r for r in client.get(url, headers=p).json()["items"] if r["title"] == "Prescription added")
    w_alert = next(r for r in client.get(url, headers=w).json()["items"] if r["title"] == "Prescription added")
    assert w_alert["patient_id"] == patient_id
    assert p_alert["patient_id"] is None
    assert not p_alert["read"]
    assert not any(r["title"] == "Prescription added" for r in client.get(url, headers=outsider).json()["items"])
    assert client.get(url, headers=admin).json()["items"] == []
    assert client.patch(f"{url}/{p_alert['id']}/read", headers=w, json={"read": True}).status_code == 404
    assert client.patch(f"{url}/{p_alert['id']}/read", headers=p, json={"read": True}).status_code == 200
    assert not any(r["id"] == p_alert["id"] for r in client.get(url, headers=p, params={"unread_only": True}).json()["items"])
    assert client.patch(f"{url}/{p_alert['id']}/read", headers=p, json={"read": False}).status_code == 200
    assert client.post(f"{url}/read-all", headers=p).status_code == 200
    assert client.get(f"{url}/count", headers=p).json()["unread_count"] == 0

    assert client.post(f"{API}/admin/users/{patient_id}/assign-worker", headers=admin, params={"worker_id": other["id"]}).status_code == 200
    assert not any(r["id"] == w_alert["id"] for r in client.get(url, headers=w).json()["items"])
    assert client.patch(f"{url}/{w_alert['id']}/read", headers=w, json={"read": True}).status_code == 404

    with SessionLocal() as db:
        db.get(PortalNotification, p_alert["id"]).created_at = utcnow() - timedelta(days=7, seconds=1)
        db.commit()
    assert not any(r["id"] == p_alert["id"] for r in client.get(url, headers=p).json()["items"])
    assert client.patch(f"{url}/{p_alert['id']}/read", headers=p, json={"read": False}).status_code == 404
    assert client.get(f"{API}/prescriptions/{record.json()['id']}", headers=p).status_code == 200


def test_admin_inbox_and_viewed_scope(client):
    admin = login(client, "9000000000", "AdminPass123")
    register_worker(client)
    worker = login(client, "9123456780")
    url = f"{API}/notifications"
    for phone in ("9123456780", "9000000000", "9123456780"):
        response = client.post(f"{API}/auth/password-reset-requests", json={"phone_or_email": phone})
        assert response.status_code == 201
    first, second = client.get(url, headers=admin).json()["items"]
    assert first["route"] == "users"
    assert first["title"] == "Password reset request"
    viewed = {"ids": [first["id"]]}
    assert client.post(url + "/viewed", headers=worker, json=viewed).status_code == 200
    assert client.get(url + "/count", headers=admin).json()["unread_count"] == 2
    assert client.post(url + "/viewed", headers=admin, json=viewed).json()["unread_count"] == 1
    assert client.post(url + "/viewed", headers=admin, json={"ids": [second["id"]]}).json()["unread_count"] == 0
    assert all(item["read"] for item in client.get(url, headers=admin).json()["items"])


def test_admin_registration_and_booking_updates(client):
    admin = login(client, "9000000000", "AdminPass123")
    register_patient(client)
    worker = register_worker(client).json()
    patient = login(client, "9876543210")
    assert client.patch(f"{API}/admin/workers/{worker['id']}/verify", headers=admin).status_code == 200
    for role, phone, fields in [
        ("patient", "9876543211", {"worker_id": worker["id"]}),
        ("worker", "9123456782", {"profile": {"facility_name": "Test clinic", "worker_type": "asha"}}),
    ]:
        result = client.post(f"{API}/auth/{role}-registration-requests", json={
            "full_name": "New Applicant", "phone": phone, "password": "Passw0rd!", **fields,
        })
        assert result.status_code == 201, result.text
    from .test_appointments import publish_doctor
    _, slots = publish_doctor(client, admin, utcnow() + timedelta(days=2))
    booking = client.post(f"{API}/appointments", headers=patient, json={"slot_id": slots[0]["id"]})
    assert booking.status_code == 201, booking.text
    items = client.get(f"{API}/notifications", headers=admin).json()["items"]
    assert {item["title"]: item["route"] for item in items} == {
        "New patient registration request": "users",
        "New health worker registration request": "users",
        "Appointment requested": "appointments",
    }
    for phone in ("9876543210", "9123456780"):
        assert client.post(f"{API}/auth/password-reset-requests", json={"phone_or_email": phone}).status_code == 201
    client.post(f"{API}/notifications/read-all", headers=admin)
    pending = client.get(f"{API}/admin/dashboard", headers=admin).json()["pending"]
    assert pending == {"patient_signups": 1, "worker_signups": 1, "worker_verification": 0,
                       "password_resets": 1, "appointment_requests": 1}
