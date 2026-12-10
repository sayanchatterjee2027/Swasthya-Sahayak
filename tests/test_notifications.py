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
    assert client.get(url, headers=admin).status_code == 403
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
