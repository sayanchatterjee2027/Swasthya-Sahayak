"""Admin overview uses live aggregates and does not expose private document contents."""
from datetime import datetime, timedelta, timezone
from .conftest import API, login, register_patient, register_worker


def test_dashboard_access_and_live_counts(client):
    from app.database import SessionLocal
    from app.models import Appointment, HealthcareFacility, PatientWorkerLink, User
    p = register_patient(client)
    assert p.status_code == 201, p.text
    second = register_worker(client, phone="9123456790")
    assert second.status_code == 200, second.text
    patient_id = p.json()["id"]
    worker_id = second.json()["id"]
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add(PatientWorkerLink(patient_id=patient_id, worker_id=worker_id))
        db.add(HealthcareFacility(name="Diagnostic Centre", facility_type="diagnostic_center", is_active=True))
        db.add(Appointment(patient_id=patient_id, doctor_name="Doctor", facility_name="Clinic",
                           scheduled_at=now + timedelta(days=2), status="confirmed"))
        db.get(User, patient_id).created_at = now - timedelta(days=15)
        db.commit()
    admin = login(client, "9000000000", "AdminPass123")
    result = client.get(f"{API}/admin/dashboard?days=7", headers=admin)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["patients"]["total"] == data["patients"]["allocated"] == 1
    assert data["workers"]["total"] == 2
    assert sum(data["workers"]["by_type"].values()) == 2
    assert data["appointments"]["upcoming_confirmed"] == 1
    assert data["facilities"]["diagnostic_centres"] == 1
    assert data["activity"]["patients"] == 0
    assert data["activity"]["appointments"] == 1
    assert data["recent_patients"][0]["id"] == patient_id
    assert "hashed_password" not in data["recent_patients"][0]
    assert client.get(f"{API}/admin/dashboard?days=30", headers=admin).json()["activity"]["patients"] == 1
    assert client.get(f"{API}/admin/dashboard?days=0", headers=admin).status_code == 422
    patient = login(client, "9876543210")
    assert client.get(f"{API}/admin/dashboard", headers=patient).status_code == 403
