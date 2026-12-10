import os
import tempfile

# Must be set BEFORE the app is imported so the app uses SQLite instead of PostgreSQL.
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="hc_uploads_")
os.environ["SECRET_KEY"] = "test-only-signing-key-with-at-least-32-bytes"
os.environ["FIRST_ADMIN_PHONE"] = "9000000000"
os.environ["FIRST_ADMIN_PASSWORD"] = "AdminPass123"
os.environ["FIRST_ADMIN_EMAIL"] = "admin@example.com"

import pytest
from fastapi.testclient import TestClient

from app.database import Base, engine
from app.main import app

API = "/api/v1"


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    with TestClient(app) as c:  # lifespan creates tables + seeds admin
        yield c


def _admin_headers(client):
    return login(client, "9000000000", "AdminPass123")


def register_worker(client, phone="9123456780", name="Asha Worker"):
    admin = _admin_headers(client)
    existing = client.get(f"{API}/admin/users", params={"role": "healthcare_worker", "q": phone}, headers=admin)
    if existing.status_code == 200:
        match = next((u for u in existing.json() if u["phone"] == phone), None)
        if match:
            return _worker_detail(client, match["id"], phone)
    body = {"full_name": name, "phone": phone, "password": "Passw0rd!",
            "role": "healthcare_worker", "worker_type": "asha", "facility_name": "Serampore PHC",
            "permissions": ["view_own_records", "edit_own_profile", "view_assigned_patients",
                            "edit_assigned_patient_profiles", "upload_patient_documents",
                            "manage_prescriptions", "manage_reminders", "create_patient_accounts",
                            "use_ai_assistance"]}
    created = client.post(f"{API}/admin/accounts", json=body, headers=admin)
    if created.status_code != 201:
        return created
    worker_headers = login(client, phone)
    profile = client.put(f"{API}/workers/me/profile",
                         json={"languages_spoken": ["bn", "hi"]}, headers=worker_headers)
    if profile.status_code != 200:
        return profile
    return client.get(f"{API}/users/me", headers=worker_headers)


def _worker_detail(client, worker_id, phone):
    headers = login(client, phone)
    return client.get(f"{API}/users/me", headers=headers)


def register_patient(client, phone="9876543210", name="Rina Das", lang="bn", **extra):
    worker = register_worker(client)
    if worker.status_code != 200:
        return worker
    worker_id = worker.json()["id"]
    profile = extra.pop("profile", None)
    body = {"full_name": name, "phone": phone, "password": "Passw0rd!",
            "preferred_language": lang, "role": "patient", "worker_id": worker_id,
            "permissions": ["view_own_records", "edit_own_profile", "upload_own_documents", "use_ai_assistance"]}
    body.update(extra)
    created = client.post(f"{API}/admin/accounts", json=body, headers=_admin_headers(client))
    if created.status_code != 201 or not profile:
        return created
    patient_headers = login(client, phone)
    updated = client.put(f"{API}/patients/me/profile", json=profile, headers=patient_headers)
    return created if updated.status_code == 200 else updated


def login(client, username, password="Passw0rd!"):
    r = client.post(f"{API}/auth/login", data={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
