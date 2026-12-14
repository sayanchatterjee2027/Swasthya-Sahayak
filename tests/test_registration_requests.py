from .conftest import API, login, register_worker

PASSWORD = "Passw0rd!"


def signup_data(phone, name, **kwargs):
    return {"phone": phone, "full_name": name, "password": PASSWORD, "preferred_language": "en", **kwargs}


def signin(client, phone):
    return client.post(f"{API}/auth/login", data={"username": phone, "password": PASSWORD})


def test_worker_self_registration_requires_admin_approval(client):
    admin = login(client, "9000000000", "AdminPass123")
    endpoint = f"{API}/auth/worker-registration-requests"
    body = signup_data("9123456788", "New Health Worker", email="new@example.com",
                       profile={"worker_type": "nurse", "facility_name": "Test PHC",
                                "registration_number": "RN-123", "languages_spoken": ["bn","en"]})
    r = client.post(endpoint, json=body)
    assert r.status_code == 201, r.text
    request_id = r.json()["request_id"]
    assert signin(client, body["phone"]).status_code == 401
    assert client.post(endpoint, json={**body, "phone": "9123456789"}).status_code == 409
    requests = client.get(f"{API}/admin/registration-requests", headers=admin).json()
    assert requests["workers"][0]["registration_number"] == "RN-123"
    assert "hashed_password" not in requests["workers"][0]
    approve = f"{API}/admin/worker-registration-requests/{request_id}/approve"
    assert client.post(approve).status_code == 401
    other_worker = register_worker(client)
    assert other_worker.status_code == 200
    worker_headers = login(client, "9123456780")
    assert client.post(approve, headers=worker_headers).status_code == 403
    approved = client.post(approve, headers=admin)
    assert approved.status_code == 200, approved.text
    assert client.post(approve, headers=admin).status_code == 404
    h = login(client, body["phone"])
    profile = client.get(f"{API}/workers/me/profile", headers=h).json()
    assert profile["worker_type"] == "nurse"
    assert profile["is_verified"] is False
    assert profile["languages_spoken"] == ["bn","en"]
    assert client.get(f"{API}/admin/registration-requests", headers=admin).json()["workers"] == []
    reject_body = signup_data("9123456789","Rejected Worker",profile={"worker_type":"asha","facility_name":"Test PHC"})
    rejected = client.post(endpoint, json=reject_body)
    assert rejected.status_code == 201
    assert client.post(f"{API}/admin/worker-registration-requests/{rejected.json()['request_id']}/reject", headers=admin).status_code == 200
    assert signin(client, reject_body["phone"]).status_code == 401


def test_patient_request_visible_to_worker_and_admin_either_can_approve_once(client):
    admin = login(client, "9000000000", "AdminPass123")
    worker = register_worker(client)
    worker_id = worker.json()["id"]
    assert client.patch(f"{API}/admin/workers/{worker_id}/verify", headers=admin).status_code == 200
    wh = login(client,"9123456780")
    another = register_worker(client, phone="9123456781", name="Other Worker")
    assert another.status_code == 200
    outsider = login(client,"9123456781")
    endpoint = f"{API}/auth/patient-registration-requests"
    body = signup_data("9876543218","New Patient",worker_id=worker_id,email="patient@example.com",
                       profile={"date_of_birth":"2000-01-01","district":"Nadia"})
    r = client.post(endpoint,json=body)
    assert r.status_code == 201, r.text
    rid = r.json()["request_id"]
    assert signin(client,body["phone"]).status_code == 401
    assert client.post(endpoint,json=body).status_code == 409
    assert client.post(f"{API}/auth/worker-registration-requests",json=signup_data(body["phone"],"Duplicate",profile={"facility_name":"Clinic"})).status_code == 409
    assert client.get(f"{API}/admin/registration-requests",headers=admin).json()["patients"][0]["id"] == rid
    assert client.get(f"{API}/workers/me/patient-registration-requests",headers=wh).json()[0]["id"] == rid
    assert client.get(f"{API}/workers/me/patient-registration-requests",headers=outsider).json() == []
    worker_approval = f"{API}/workers/me/patient-registration-requests/{rid}/approve"
    assert client.post(worker_approval,headers=outsider).status_code == 404
    admin_approval = f"{API}/admin/patient-registration-requests/{rid}/approve"
    approved = client.post(admin_approval,headers=admin)
    assert approved.status_code == 200, approved.text
    assert client.post(worker_approval,headers=wh).status_code == 404
    h = login(client,body["phone"])
    assert client.get(f"{API}/patients/me/profile",headers=h).json()["date_of_birth"] == "2000-01-01"
    assert client.get(f"{API}/workers/me/patients",headers=wh).json()[0]["phone"] == body["phone"]
    # The registration selection is the saved allocation and must be returned
    # even if the admin filters the table to patients only.
    patient_id = approved.json()["user"]["id"]
    patient_row = next(row for row in client.get(f"{API}/admin/users?role=patient", headers=admin).json()
                       if row["id"] == patient_id)
    assert patient_row["worker_id"] == worker_id
    assert patient_row["worker_name"] == worker.json()["full_name"]
    assert patient_row["worker_is_active"] is True
    assert client.get(f"{API}/admin/registration-requests",headers=admin).json()["patients"] == []
    second = client.post(endpoint,json=signup_data("9876543219","Second Patient",worker_id=worker_id))
    assert second.status_code == 201, second.text
    sid = second.json()["request_id"]
    assert client.post(f"{API}/workers/me/patient-registration-requests/{sid}/approve",headers=wh).status_code == 200
    assert client.post(f"{API}/admin/patient-registration-requests/{sid}/approve",headers=admin).status_code == 404
    assert signin(client,"9876543219").status_code == 200
    second_row = next(row for row in client.get(f"{API}/admin/users?role=patient", headers=admin).json()
                      if row["phone"] == "9876543219")
    assert second_row["worker_id"] == worker_id and second_row["worker_name"] == worker.json()["full_name"]
    assert client.post(f"{API}/admin/users/{patient_id}/assign-worker?worker_id={worker_id}",headers=admin).status_code == 200
    other_id = another.json()["id"]
    assert client.post(f"{API}/admin/users/{patient_id}/assign-worker?worker_id={other_id}", headers=admin).status_code == 200
    updated = next(row for row in client.get(f"{API}/admin/users?role=patient", headers=admin).json()
                   if row["id"] == patient_id)
    assert updated["worker_id"] == other_id and updated["worker_name"] == another.json()["full_name"]
    assert client.patch(f"{API}/admin/users/{other_id}/active?is_active=false",headers=admin).status_code == 200
    updated = next(row for row in client.get(f"{API}/admin/users?role=patient", headers=admin).json()
                   if row["id"] == patient_id)
    assert updated["worker_id"] == other_id and updated["worker_is_active"] is False
