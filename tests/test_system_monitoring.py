"""Monitoring is admin-only, aggregate, persistent, and honest about unknown services."""
from datetime import timedelta
import httpx
from sqlalchemy import delete

from app import system_monitoring as sm
from app.config import settings
from app.database import SessionLocal
from app.models import SystemMetricMinute, utcnow
from .conftest import API, _admin_headers, login, register_patient


def test_system_monitoring_access_and_real_metrics(client, monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "demo")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "not-a-real-key")
    admin = _admin_headers(client)
    assert client.get(f"{API}/admin/system-monitoring").status_code == 401
    assert register_patient(client).status_code == 201
    patient = login(client, "9876543210")
    for method, path in (("GET", ""), ("POST", "/check-ai")):
        assert client.request(method, f"{API}/admin/system-monitoring{path}", headers=patient).status_code == 403
    # Isolate the sample from registration/login traffic.
    with SessionLocal() as db:
        db.execute(delete(SystemMetricMinute))
        db.commit()
    assert client.get(f"{API}/users/me", headers=admin).status_code == 200
    assert client.get(f"{API}/not-a-route?private=never-store-this", headers=admin).status_code == 404
    sm.record_api_metric(503, 250)
    sm.record_api_metric(500, 500)
    response = client.get(f"{API}/admin/system-monitoring?hours=1", headers=admin)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["database"]["status"] == "healthy"
    assert data["server"]["instance_uptime_seconds"] >= 0
    assert data["ai"]["status"] == "demo"
    p = data["performance"]
    assert p["requests"] == 4 and p["server_errors"] == 2 and p["client_errors"] == 1
    assert p["server_error_rate"] == 50 and p["max_latency_ms"] >= 500
    assert sum(item["requests"] for item in p["trend"]) == 4
    assert len(p["trend"]) == 12
    assert "never-store-this" not in response.text and "not-a-real-key" not in response.text
    assert client.get(f"{API}/admin/system-monitoring?hours=1", headers=admin).json()["performance"]["requests"] == 4
    assert client.get(f"{API}/admin/system-monitoring?hours=2", headers=admin).status_code == 422
    assert client.post(f"{API}/activity/event", headers=admin, json={"event":"page_view","page":"systemMonitoring"}).status_code == 204


def test_probe_and_scheduler_actual_results(client, monkeypatch):
    admin = _admin_headers(client)
    monkeypatch.setattr(settings, "AI_PROVIDER", "openai")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "mock-secret")
    monkeypatch.setattr(settings, "OPENAI_MODEL", "test-model")
    def fake_get(url, **kwargs):
        assert url.endswith("/models/test-model")
        assert kwargs["follow_redirects"] is False
        assert "json" not in kwargs
        return httpx.Response(200, json={"id":"test-model"})
    monkeypatch.setattr(sm.httpx, "get", fake_get)
    url = f"{API}/admin/system-monitoring"
    assert client.get(url, headers=admin).json()["ai"]["status"] == "not_checked"
    probe = client.post(url+"/check-ai", headers=admin)
    assert probe.status_code == 200 and probe.json()["status"] == "healthy"
    assert client.get(url, headers=admin).json()["ai"]["status"] == "healthy"
    monkeypatch.setattr(sm.httpx, "get", lambda *a, **k: httpx.Response(401, json={"error":"secret"}))
    failure = client.post(url+"/check-ai", headers=admin)
    assert failure.json()["status"] == "unavailable" and "secret" not in failure.text
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(settings, "REMINDER_CRON_SECRET", None)
    assert client.get(url, headers=admin).json()["notifications"]["scheduler"]["status"] == "not_configured"
    monkeypatch.setattr(settings, "REMINDER_CRON_SECRET", "mock-cron-secret")
    assert client.get(url, headers=admin).json()["notifications"]["scheduler"]["status"] == "not_checked"
    assert client.get(f"{API}/reminders/cron", headers={"Authorization":"Bearer mock-cron-secret"}).status_code == 200
    scheduler = client.get(url, headers=admin).json()["notifications"]["scheduler"]
    assert scheduler["status"] == "healthy" and scheduler["checked_at"]
    # A stale heartbeat may never be presented as a currently healthy scheduler.
    with SessionLocal() as db:
        from app.models import SystemServiceCheck
        db.get(SystemServiceCheck,"scheduler_external").checked_at = utcnow()-timedelta(minutes=6)
        db.commit()
    assert client.get(url, headers=admin).json()["notifications"]["scheduler"]["status"] == "stale"


def test_no_samples_and_database_failure(client, monkeypatch):
    admin = _admin_headers(client)
    with SessionLocal() as db:
        db.execute(delete(SystemMetricMinute))
        db.commit()
    perf = client.get(f"{API}/admin/system-monitoring",headers=admin).json()["performance"]
    assert perf["requests"] == 0 and perf["average_latency_ms"] is None and perf["server_error_rate"] is None
    from sqlalchemy.exc import OperationalError
    def unavailable():
        raise OperationalError("private-db-url", {}, Exception("secret"))
    monkeypatch.setattr(sm, "SessionLocal", unavailable)
    public = client.get("/health")
    assert public.status_code == 503
    assert public.json()["database_reachable"] is False
    assert "private-db-url" not in public.text
    # Failed instrumentation must not disrupt a normal endpoint.
    assert client.get(f"{API}/users/me", headers=admin).status_code == 200
