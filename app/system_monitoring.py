"""Aggregate operational measurements; never record user, request or medical details."""
import logging
import os
import time
from datetime import timedelta, timezone
from threading import Lock
from urllib.parse import quote

import httpx
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from .config import settings
from .database import SessionLocal
from .models import SystemMetricMinute, SystemServiceCheck, utcnow
from .nlp.llm import provider

STARTED_AT = utcnow()
STARTED_TICK = time.monotonic()
RETENTION_DAYS = 7
PERIODS = (1, 24, 168)
_lock = Lock()
_last_prune = None
logger = logging.getLogger(__name__)


def iso(value):
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def minute(value):
    return value.replace(second=0, microsecond=0)


def insert_for(db, model):
    return (pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert)(model)


def record_api_metric(code, elapsed_ms):
    """Atomic, shared-database minute buckets. A storage failure never breaks care."""
    global _last_prune
    now = utcnow()
    elapsed_ms = max(0, round(elapsed_ms))
    try:
        with SessionLocal() as db:
            t = SystemMetricMinute
            values = dict(bucket=minute(now), requests=1, client_errors=int(400 <= code < 500),
                          server_errors=int(code >= 500), latency_total_ms=elapsed_ms,
                          latency_max_ms=elapsed_ms)
            insert = insert_for(db, t).values(**values)
            db.execute(insert.on_conflict_do_update(index_elements=[t.bucket], set_={
                "requests": t.requests + 1,
                "client_errors": t.client_errors + values["client_errors"],
                "server_errors": t.server_errors + values["server_errors"],
                "latency_total_ms": t.latency_total_ms + elapsed_ms,
                "latency_max_ms": func.greatest(t.latency_max_ms, elapsed_ms)
                if db.bind.dialect.name == "postgresql" else func.max(t.latency_max_ms, elapsed_ms),
            }))
            db.commit()
            # Do not retain request buckets indefinitely. At most hourly per instance.
            with _lock:
                tick = time.monotonic()
                if _last_prune is None or tick - _last_prune >= 3600:
                    db.execute(delete(t).where(t.bucket < minute(now - timedelta(days=RETENTION_DAYS))))
                    db.commit()
                    _last_prune = tick
    except SQLAlchemyError:
        logger.warning("System metric storage unavailable")


async def monitoring_middleware(request, call_next):
    path = request.url.path
    prefix = settings.API_PREFIX
    # Ignore static files, public health checks and monitoring polls themselves.
    if not path.startswith(prefix + "/") or path.startswith(prefix + "/admin/system-monitoring"):
        return await call_next(request)
    start = time.perf_counter()
    code = 500
    try:
        response = await call_next(request)
        code = response.status_code
        return response
    finally:
        await run_in_threadpool(record_api_metric, code, (time.perf_counter() - start) * 1000)


def database_health():
    started = time.perf_counter()
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1")).scalar_one()
        return {"status": "healthy", "latency_ms": round((time.perf_counter()-started)*1000, 1)}
    except SQLAlchemyError:
        return {"status": "unavailable", "latency_ms": None}


def record_service_check(service, status, detail, checked_at=None):
    """Persist the most recent completed check/run, without any payload or exception text."""
    checked_at = checked_at or utcnow()
    try:
        with SessionLocal() as db:
            t = SystemServiceCheck
            insert = insert_for(db, t).values(service=service, status=status, detail=detail, checked_at=checked_at)
            db.execute(insert.on_conflict_do_update(index_elements=[t.service],
                set_={"status": status, "detail": detail, "checked_at": checked_at},
                where=t.checked_at <= checked_at))
            db.commit()
    except SQLAlchemyError:
        logger.warning("System service check storage unavailable")


def service_check(db, service, stale_minutes):
    row = db.get(SystemServiceCheck, service)
    if row is None:
        return {"status": "not_checked", "checked_at": None, "detail": None}
    checked = row.checked_at
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=timezone.utc)
    stale = utcnow() - checked > timedelta(minutes=stale_minutes)
    return {"status": "stale" if stale else row.status, "last_status": row.status,
            "checked_at": iso(checked), "detail": row.detail}


def check_ai_service():
    """Check access to the configured model, without generation, patient data or billable prompts."""
    if provider() != "openai":
        return {"status": "demo", "detail": "Offline demo mode; no external AI check."}
    if not settings.OPENAI_API_KEY:
        return {"status": "not_configured", "detail": "AI API key is not configured."}
    try:
        response = httpx.get(settings.OPENAI_BASE_URL.rstrip("/") + "/models/" + quote(settings.OPENAI_MODEL, safe=""),
                             headers={"Authorization": "Bearer " + settings.OPENAI_API_KEY},
                             timeout=8, follow_redirects=False)
        if response.status_code == 200:
            try:
                valid_model = response.json().get("id") == settings.OPENAI_MODEL
            except (ValueError, AttributeError):
                valid_model = False
            if valid_model:
                return {"status": "healthy", "detail": "Model lookup succeeded; generation and quota not tested."}
        if response.status_code in (401, 403):
            return {"status": "unavailable", "detail": "Provider rejected model access."}
        if response.status_code == 429:
            return {"status": "unavailable", "detail": "Provider rate limit reached."}
        return {"status": "unavailable", "detail": "Model lookup did not succeed."}
    except (httpx.HTTPError, ValueError):
        return {"status": "unavailable", "detail": "AI provider could not be reached."}


def scheduler_service():
    return "scheduler_external" if os.getenv("VERCEL") == "1" else "scheduler_local"


def metrics(db, hours):
    end = minute(utcnow())
    start = end - timedelta(hours=hours) + timedelta(minutes=1)
    rows = db.scalars(select(SystemMetricMinute).where(SystemMetricMinute.bucket >= start,
                      SystemMetricMinute.bucket <= end).order_by(SystemMetricMinute.bucket)).all()
    requests = sum(r.requests for r in rows)
    errors = sum(r.server_errors for r in rows)
    slots = [{"requests": 0, "server_errors": 0} for _ in range(12)]
    step = hours * 60 // 12
    for r in rows:
        bucket = r.bucket if r.bucket.tzinfo else r.bucket.replace(tzinfo=timezone.utc)
        idx = min(11, max(0, int((bucket - start).total_seconds() // 60) // step))
        slots[idx]["requests"] += r.requests
        slots[idx]["server_errors"] += r.server_errors
    for i, item in enumerate(slots):
        item["start"] = iso(start + timedelta(minutes=i*step))
    return {"hours": hours, "requests": requests, "server_errors": errors,
            "client_errors": sum(r.client_errors for r in rows),
            "server_error_rate": round(100*errors/requests, 2) if requests else None,
            "average_latency_ms": round(sum(r.latency_total_ms for r in rows)/requests, 1) if requests else None,
            "max_latency_ms": max((r.latency_max_ms for r in rows), default=None),
            "trend": slots, "first_sample_at": iso(rows[0].bucket) if rows else None,
            "last_sample_at": iso(rows[-1].bucket) if rows else None}
