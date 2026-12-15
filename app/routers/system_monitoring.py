"""Admin-only system health and anonymous, database-wide API aggregates."""
import os
import time

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .. import system_monitoring as monitoring
from ..config import settings
from ..constants import Role
from ..database import get_db
from ..deps import require_roles
from ..models import PushSubscription, User, utcnow

router = APIRouter(prefix="/admin/system-monitoring", tags=["System monitoring"])
admin_only = require_roles(Role.admin)


@router.get("")
def system_status(response: Response, hours: int = Query(24),
                  db: Session = Depends(get_db), _: User = Depends(admin_only)):
    from fastapi import HTTPException
    if hours not in monitoring.PERIODS:
        raise HTTPException(422, "Choose 1, 24 or 168 hours")
    response.headers["Cache-Control"] = "no-store"
    external = os.getenv("VERCEL") == "1"
    mode = monitoring.provider()
    ai_configured = bool(settings.OPENAI_API_KEY) and mode == "openai"
    db_health = monitoring.database_health()
    try:
        performance = monitoring.metrics(db, hours)
        ai = monitoring.service_check(db, "ai_model", 30) if ai_configured else {
            "status": "demo" if mode == "demo" else "not_configured", "checked_at": None, "detail": None}
        scheduler = monitoring.service_check(db, monitoring.scheduler_service(), 5)
        subscriptions = db.scalar(select(func.count()).select_from(PushSubscription))
    except SQLAlchemyError:
        db.rollback()
        performance = None
        ai = scheduler = {"status": "unknown", "checked_at": None, "detail": None}
        subscriptions = None
    cron_configured = bool(settings.REMINDER_CRON_SECRET)
    if external and not cron_configured:
        scheduler = {"status": "not_configured", "checked_at": None, "detail": "External scheduler secret is missing."}
    return {
        "checked_at": monitoring.iso(utcnow()), "database": db_health,
        "server": {"status": "healthy", "mode": "serverless" if external else "always_on",
                   "instance_started_at": monitoring.iso(monitoring.STARTED_AT),
                   "instance_uptime_seconds": int(time.monotonic() - monitoring.STARTED_TICK)},
        "performance": performance,
        "retention_days": monitoring.RETENTION_DAYS,
        "ai": {**ai, "mode": mode, "configured": ai_configured},
        "notifications": {
            "scheduler": {**scheduler, "mode": "external" if external else "local"},
            "web_push_configured": bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY),
            "device_subscriptions": subscriptions,
            "sms_configured": bool(settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN and settings.TWILIO_FROM_NUMBER),
        },
    }


@router.post("/check-ai")
def probe_ai(response: Response, _: User = Depends(admin_only)):
    response.headers["Cache-Control"] = "no-store"
    result = monitoring.check_ai_service()
    checked_at = utcnow()
    monitoring.record_service_check("ai_model", result["status"], result["detail"], checked_at)
    return {**result, "checked_at": monitoring.iso(checked_at)}
