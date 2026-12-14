from datetime import timedelta

from app.database import SessionLocal
from app.models import ActivityLog, utcnow
from .conftest import API, _admin_headers, login, register_patient


def test_activity_logs_admin_only_and_metadata_only(client):
    assert client.get("/app/", headers={"user-agent":"Mozilla/5.0 (iPhone; Mobile)"}).status_code == 200
    assert client.post(f"{API}/auth/login", data={"username":"private@example.com","password":"wrong-secret"}).status_code == 401
    patient = register_patient(client)
    assert patient.status_code == 201, patient.text
    pid = patient.json()["id"]
    headers = login(client, "9876543210")
    mobile = {**headers, "user-agent":"Mozilla/5.0 (iPhone; Mobile) unique-agent-secret"}
    assert client.post(f"{API}/activity/event", json={"event":"page_view","page":"appointments"}, headers=mobile).status_code == 204
    assert client.post(f"{API}/activity/event", json={"event":"page_view","page":"patient-123-secret"}, headers=headers).status_code == 422
    assert client.post(f"{API}/activity/event", json={"event":"page_view","page":"dashboard","details":"sensitive"}, headers=headers).status_code == 422
    assert client.post(f"{API}/activity/event", json={"event":"logout"}, headers=headers).status_code == 204
    assert client.get(f"{API}/admin/activity-logs", headers=headers).status_code == 403
    assert client.get(f"{API}/admin/activity-logs").status_code == 401
    assert client.post(f"{API}/activity/event", json={"event":"logout"}).status_code == 401
    admin = _admin_headers(client)
    result = client.get(f"{API}/admin/activity-logs", headers=admin)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    data = result.json()
    assert data["counts"]["website_view"] >= 1
    assert data["counts"]["login_failed"] == 1
    assert data["counts"]["account"] >= 1
    assert data["counts"]["access_denied"] >= 2
    for secret in ["wrong-secret","private@example.com","unique-agent-secret","patient-123-secret","Passw0rd!","hashed_password","sensitive"]:
        assert secret not in result.text
    filtered = client.get(f"{API}/admin/activity-logs", params={"event":"page_view","role":"patient","user_id":pid}, headers=admin)
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["total"] == 1
    entry = filtered.json()["items"][0]
    assert entry["actor_id"] == pid
    assert entry["action"] == "Appointments"
    assert entry["device"] == "Mobile"
    assert entry["occurred_at"].endswith("+00:00")
    assert client.get(f"{API}/admin/activity-logs?days=91", headers=admin).status_code == 422
    assert client.get(f"{API}/admin/activity-logs?event=not-real", headers=admin).status_code == 422
    assert client.get(f"{API}/admin/activity-logs?limit=1", headers=admin).json()["limit"] == 1
    assert client.get(f"{API}/admin/activity-logs?limit=1&offset=1", headers=admin).json()["items"][0]["id"] != data["items"][0]["id"]
    assert client.delete(f"{API}/admin/users/{pid}", headers=admin).status_code == 204
    after = client.get(f"{API}/admin/activity-logs?role=patient&event=page_view",headers=admin).json()
    assert after["items"][0]["actor_id"] is None
    assert after["items"][0]["actor_name"] is None


def test_retention_and_worker_access(client, monkeypatch):
    from app import activity
    from .conftest import register_worker
    assert register_worker(client).status_code == 200
    worker = login(client, "9123456780")
    assert client.get(f"{API}/admin/activity-logs",headers=worker).status_code == 403
    admin = _admin_headers(client)
    with SessionLocal() as db:
        db.add(ActivityLog(event_type="website_view", action="Old entry", device="Unknown",
                           occurred_at=utcnow()-timedelta(days=91), status_code=200))
        db.commit()
    assert "Old entry" not in client.get(f"{API}/admin/activity-logs?days=90",headers=admin).text
    monkeypatch.setattr(activity,"_last_prune",None)
    assert client.post(f"{API}/activity/event",json={"event":"page_view","page":"users"},headers=admin).status_code == 204
    assert client.post(f"{API}/activity/event",json={"event":"page_view","page":"patientDirectory"},headers=admin).status_code == 204
    assert "Patient directory" in client.get(f"{API}/admin/activity-logs?event=page_view",headers=admin).text
    with SessionLocal() as db:
        assert db.query(ActivityLog).filter_by(action="Old entry").count() == 0
