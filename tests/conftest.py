import os
import tempfile

# Must be set BEFORE the app is imported so the app uses SQLite instead of PostgreSQL.
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="hc_uploads_")
os.environ["SECRET_KEY"] = "test-secret"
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


def register_patient(client, phone="9876543210", name="Rina Das", lang="bn", **extra):
    body = {"full_name": name, "phone": phone, "password": "Passw0rd!", "preferred_language": lang, **extra}
    return client.post(f"{API}/auth/register/patient", json=body)


def register_worker(client, phone="9123456780", name="Asha Worker"):
    body = {
        "full_name": name,
        "phone": phone,
        "password": "Passw0rd!",
        "profile": {"worker_type": "asha", "facility_name": "Serampore PHC", "languages_spoken": ["bn", "hi"]},
    }
    return client.post(f"{API}/auth/register/healthcare-worker", json=body)


def login(client, username, password="Passw0rd!"):
    r = client.post(f"{API}/auth/login", data={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
