"""Remembered sessions are durable, scoped to the account and revocable."""
from datetime import timedelta

from fastapi.testclient import TestClient

from app.browser_sessions import COOKIE_NAME, digest
from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import BrowserSession, utcnow
from app.security import create_access_token, decode_access_token
from .conftest import API, _admin_headers, register_patient


def signin(client, phone="9000000000", password="AdminPass123", **extra):
    response = client.post(f"{API}/auth/login", data={"username": phone, "password": password, **extra})
    assert response.status_code == 200, response.text
    return response


def headers(token):
    return {"Authorization": "Bearer " + token}


def test_remembered_session_restores_after_two_days_and_expired_access_token(client):
    response = signin(client)
    cookie = response.cookies.get(COOKIE_NAME)
    assert cookie
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=strict" in response.headers["set-cookie"]
    assert "Max-Age=" + str(settings.REMEMBERED_SESSION_DAYS * 86400) in response.headers["set-cookie"]
    assert response.headers["cache-control"] == "no-store"
    claims = decode_access_token(response.json()["access_token"])
    with SessionLocal() as db:
        session = db.get(BrowserSession, claims["sid"])
        assert session.token_hash == digest(cookie) and session.token_hash != cookie
        session.created_at = utcnow() - timedelta(days=2)
        session.expires_at = utcnow() + timedelta(days=settings.REMEMBERED_SESSION_DAYS - 2)
        db.commit()
    expired = create_access_token(int(claims["sub"]), claims["role"], claims["sid"], expires_minutes=-1)
    assert client.get(f"{API}/auth/me", headers=headers(expired)).status_code == 401
    with TestClient(app) as reopened:
        # Only the persistent cookie survives the app restart, not web storage.
        reopened.cookies.set(COOKIE_NAME, cookie, path=API + "/auth")
        refreshed = reopened.post(f"{API}/auth/refresh")
        assert refreshed.status_code == 200, refreshed.text
        assert refreshed.headers["cache-control"] == "no-store"
        token = refreshed.json()["access_token"]
        assert reopened.get(f"{API}/auth/me", headers=headers(token)).status_code == 200
        assert reopened.post(f"{API}/auth/refresh", headers=headers(expired)).status_code == 200
        # The cookie alone cannot authenticate medical record APIs.
        assert reopened.get(f"{API}/auth/me").status_code == 401
        assert reopened.post(f"{API}/auth/logout", headers=headers(token)).status_code == 204
        assert reopened.post(f"{API}/auth/refresh").status_code == 401
        assert reopened.get(f"{API}/auth/me", headers=headers(token)).status_code == 401
    # Replaying the revoked cookie on another client cannot restore access.
    assert client.post(f"{API}/auth/refresh").status_code == 401


def test_session_expiration_and_optional_remember_me(client):
    response = signin(client, remember_me="false")
    assert "Max-Age=" not in response.headers["set-cookie"]
    token = response.json()["access_token"]
    sid = decode_access_token(token)["sid"]
    with SessionLocal() as db:
        row = db.get(BrowserSession, sid)
        row.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert client.post(f"{API}/auth/refresh").status_code == 401
    assert client.get(f"{API}/auth/me", headers=headers(token)).status_code == 401


def test_session_revoked_on_deactivation_and_password_change(client):
    patient = register_patient(client).json()
    admin = _admin_headers(client)
    response = signin(client, patient["phone"], "Passw0rd!")
    patient_token = response.json()["access_token"]
    assert client.patch(f"{API}/admin/users/{patient['id']}/active?is_active=false", headers=admin).status_code == 200
    assert client.patch(f"{API}/admin/users/{patient['id']}/active?is_active=true", headers=admin).status_code == 200
    assert client.post(f"{API}/auth/refresh").status_code == 401
    assert client.get(f"{API}/auth/me", headers=headers(patient_token)).status_code == 401
    new = signin(client, patient["phone"], "Passw0rd!").json()["access_token"]
    assert client.post(f"{API}/users/me/change-password", headers=headers(new),
                       json={"current_password": "Passw0rd!", "new_password": "NewPassw0rd!"}).status_code == 204
    assert client.post(f"{API}/auth/refresh").status_code == 401
    assert client.get(f"{API}/auth/me", headers=headers(new)).status_code == 401


def test_secure_cookie_origin_checks_and_cross_account_refresh(client):
    with TestClient(app, base_url="https://testserver") as https:
        response = signin(https)
        assert "Secure" in response.headers["set-cookie"]
        assert https.post(f"{API}/auth/refresh", headers={"Origin": "https://other.example", "Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert https.post(f"{API}/auth/logout", headers={"Origin": "https://other.example"}).status_code == 403
        assert https.post(f"{API}/auth/refresh", headers={"Origin": "https://testserver"}).status_code == 200
    old = signin(client).json()["access_token"]
    new = signin(client).json()["access_token"]
    assert client.post(f"{API}/auth/refresh", headers=headers(old)).status_code == 401
    assert client.post(f"{API}/auth/logout", headers=headers(old)).status_code == 204
    assert client.get(f"{API}/auth/me", headers=headers(old)).status_code == 401
    assert client.post(f"{API}/auth/refresh", headers=headers(new)).status_code == 200
    # A malformed bearer must not prevent the device cookie from being revoked.
    assert client.post(f"{API}/auth/logout", headers=headers("invalid")).status_code == 204
    assert client.post(f"{API}/auth/refresh").status_code == 401
    assert client.get(f"{API}/auth/me", headers=headers(new)).status_code == 401


def test_staff_password_reset_revokes_remembered_session(client):
    from .conftest import register_worker
    worker = register_worker(client).json()
    admin = _admin_headers(client)
    old = signin(client, worker["phone"], "Passw0rd!").json()["access_token"]
    request = client.post(f"{API}/auth/password-reset-requests", json={"phone_or_email": worker["phone"]})
    assert request.status_code == 201
    requests = client.get(f"{API}/admin/password-reset-requests", headers=admin).json()
    row = next(r for r in requests if r["phone"] == worker["phone"])
    reset = client.post(f"{API}/password-reset-requests/{row['id']}/approve", headers=admin)
    assert reset.status_code == 200, reset.text
    assert client.get(f"{API}/auth/me", headers=headers(old)).status_code == 401
    assert client.post(f"{API}/auth/refresh").status_code == 401
    signin(client, worker["phone"], reset.json()["temporary_password"])
