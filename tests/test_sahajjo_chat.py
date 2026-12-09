from app.routers import chats


def _register_patient(client, phone, name):
    return client.post("/api/v1/auth/register/patient", json={
        "full_name": name, "phone": phone, "password": "Passw0rd!", "preferred_language": "en"
    })


def _login_headers(client, phone):
    response = client.post(
        "/api/v1/auth/login",
        data={"username": phone, "password": "Passw0rd!"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_sahajjo_conversations_are_private_and_support_crud(client):
    assert _register_patient(client, "9876500001", "Patient One").status_code == 201
    assert _register_patient(client, "9876500002", "Patient Two").status_code == 201
    one = _login_headers(client, "9876500001")
    two = _login_headers(client, "9876500002")

    created = client.post("/api/v1/chat/conversations", json={"language": "bn"}, headers=one)
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    assert client.get("/api/v1/chat/conversations", headers=one).json()[0]["id"] == conversation_id
    assert client.get(f"/api/v1/chat/conversations/{conversation_id}", headers=two).status_code == 404
    assert client.patch(f"/api/v1/chat/conversations/{conversation_id}",
                        json={"title": "Fever questions"}, headers=two).status_code == 404
    assert client.delete(f"/api/v1/chat/conversations/{conversation_id}", headers=two).status_code == 404

    renamed = client.patch(f"/api/v1/chat/conversations/{conversation_id}",
                           json={"title": "Fever questions"}, headers=one)
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Fever questions"
    assert client.delete(f"/api/v1/chat/conversations/{conversation_id}", headers=one).status_code == 204
    assert client.get(f"/api/v1/chat/conversations/{conversation_id}", headers=one).status_code == 404


def test_sahajjo_message_saves_user_and_assistant_turns(client, monkeypatch):
    assert _register_patient(client, "9876500003", "Patient Three").status_code == 201
    headers = _login_headers(client, "9876500003")
    conversation = client.post("/api/v1/chat/conversations", json={"language": "en"}, headers=headers).json()

    def fake_health_assistant(payload, db, user):
        assert "Current question: What is a fever?" in payload.question
        return {"answer": "A fever means your body temperature is higher than usual.",
                "language": "en", "provider": "test", "references": []}

    monkeypatch.setattr(chats, "health_assistant", fake_health_assistant)
    response = client.post(
        f"/api/v1/chat/conversations/{conversation['id']}/messages",
        json={"message": "What is a fever?", "language": "en"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["assistant_message"]["content"].startswith("A fever")
    saved = client.get(f"/api/v1/chat/conversations/{conversation['id']}", headers=headers).json()
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant"]
    assert saved["title"] == "What is a fever?"
