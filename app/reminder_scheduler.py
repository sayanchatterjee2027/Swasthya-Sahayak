"""Always-on process scheduler for medication reminders.

Vercel/serverless deployments must invoke the protected /reminders/cron endpoint
from an external scheduler because serverless instances do not stay alive.
"""
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler

from .database import SessionLocal
from .system_monitoring import record_service_check
from .models import MedicationReminder
from .notifications import purge_expired
from .routers.reminders import _dispatch_due_for_patient


def dispatch_due_reminders() -> dict:
    db = SessionLocal()
    try:
        patient_ids = [row[0] for row in db.query(MedicationReminder.patient_id)
                       .filter(MedicationReminder.is_active.is_(True)).distinct().all()]
        now = datetime.now(timezone.utc)
        sent = 0
        for patient_id in patient_ids:
            sent += len(_dispatch_due_for_patient(db, patient_id, now))
        record_service_check("scheduler_local", "healthy", "Reminder dispatch completed.")
        return {"patients_checked": len(patient_ids), "notifications": sent}
    except Exception:
        db.rollback()
        record_service_check("scheduler_local", "unavailable", "Reminder dispatch failed.")
        raise
    finally:
        db.close()


def clean_portal_notifications():
    with SessionLocal() as db:
        purge_expired(db)
        db.commit()


def start_reminder_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        dispatch_due_reminders,
        trigger="interval",
        minutes=1,
        id="medication-reminder-dispatch",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=30,
    )
    scheduler.add_job(clean_portal_notifications, trigger="interval", hours=1,
                      id="portal-notification-retention", replace_existing=True, max_instances=1)
    scheduler.start()
    return scheduler
