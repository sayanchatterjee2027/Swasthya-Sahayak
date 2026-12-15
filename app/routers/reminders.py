from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from base64 import b64encode
import hmac
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..notifications import notify_patient_team, notify_user, purge_expired
from ..config import settings
from ..system_monitoring import record_service_check
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, resolve_patient_id, user_has_permission
from ..models import MedicationReminder, MedicationReminderLog, PatientProfile, PushSubscription, User
from ..schemas import (
    MedicationDoseLogCreate, MedicationDoseLogOut,
    MedicationReminderCreate, MedicationReminderOut, MedicationReminderUpdate,
    PushSubscriptionDelete, PushSubscriptionIn,
)

router = APIRouter(prefix="/reminders", tags=["Medication reminders"])


def _send_caregiver_sms(phone: Optional[str]) -> bool:
    """Send a minimal alert only when the deployment has configured Twilio credentials."""
    if not phone or not (settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN and settings.TWILIO_FROM_NUMBER):
        return False
    account = settings.TWILIO_ACCOUNT_SID
    url = "https://api.twilio.com/2010-04-01/Accounts/" + account + "/Messages.json"
    body = urlencode({"To": phone, "From": settings.TWILIO_FROM_NUMBER,
                      "Body": "A scheduled medication dose was not confirmed. Please check in with the patient. This is an automated reminder, not medical advice."}).encode()
    token = b64encode((account + ":" + settings.TWILIO_AUTH_TOKEN).encode()).decode()
    request = Request(url, data=body, headers={"Authorization": "Basic " + token,
                                               "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urlopen(request, timeout=8) as response:
            return 200 <= response.status < 300
    except (HTTPError, URLError, TimeoutError, OSError):
        return False


def _send_patient_push(db: Session, patient_id: int, payload: dict) -> int:
    """Send Web Push to the patient's registered devices; no-op until VAPID is configured."""
    if not (settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY):
        return 0
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        return 0
    sent = 0
    subscriptions = db.query(PushSubscription).filter(PushSubscription.user_id == patient_id).all()
    for sub in subscriptions:
        try:
            webpush(
                subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                data=json.dumps(payload),
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": settings.VAPID_SUBJECT},
                ttl=3600,
            )
            sent += 1
        except WebPushException as exc:
            response = getattr(exc, "response", None)
            if response is not None and getattr(response, "status_code", None) in (404, 410):
                db.delete(sub)
        except Exception:
            # A failed device must not block other patients' reminders.
            continue
    return sent


def _dispatch_due_for_patient(db: Session, patient_id: int, now_utc: datetime) -> list:
    results = []
    rows = (db.query(MedicationReminder).filter(
        MedicationReminder.patient_id == patient_id, MedicationReminder.is_active.is_(True)
    ).with_for_update().all())
    for row in rows:
        try:
            tz = ZoneInfo(row.timezone_name)
        except (ZoneInfoNotFoundError, ValueError):
            continue
        local_now = now_utc.astimezone(tz)
        hour, minute = map(int, row.reminder_time.split(':'))
        weekdays = [int(x) for x in (row.days_of_week or '').split(',') if x]
        candidates = []
        for scheduled_date in (local_now.date(), local_now.date() - timedelta(days=1)):
            if scheduled_date < row.start_date or (row.end_date and scheduled_date > row.end_date):
                continue
            if scheduled_date.weekday() not in weekdays:
                continue
            candidate = datetime.combine(scheduled_date, datetime.min.time(), tzinfo=tz).replace(hour=hour, minute=minute)
            if candidate <= local_now:
                candidates.append(candidate)
        if not candidates:
            continue
        scheduled_local = max(candidates)
        scheduled_utc = scheduled_local.astimezone(timezone.utc)
        last_notified = row.last_notified_for
        if last_notified is not None:
            if last_notified.tzinfo is None:
                last_notified = last_notified.replace(tzinfo=timezone.utc)
            else:
                last_notified = last_notified.astimezone(timezone.utc)
        existing = db.query(MedicationReminderLog).filter(
            MedicationReminderLog.reminder_id == row.id,
            MedicationReminderLog.scheduled_for == scheduled_utc
        ).first()
        if existing:
            continue
        elapsed = (local_now - scheduled_local).total_seconds()
        if elapsed >= 3600:
            db.add(MedicationReminderLog(
                reminder_id=row.id, patient_id=patient_id, scheduled_for=scheduled_utc,
                status="missed",
                note="Automatically marked missed after a 60-minute grace period. Review and correct this record if needed.",
                recorded_by_id=None
            ))
            db.flush()
            notify_patient_team(db, patient_id, None, "Missed dose recorded", "reminders", "medication")
            # A due alert may already have been sent at the scheduled time. The first
            # missed-dose log is a separate event and must still notify the patient/caregiver.
            row.last_notified_for = scheduled_utc
            label = row.medicine_name + ((" · " + row.dosage) if row.dosage else "")
            push_sent = _send_patient_push(db, patient_id, {
                "title": "Missed dose recorded", "body": label + ". Please check your medication log.",
                "url": "/app/"
            })
            alert_sent = False
            if row.caregiver_alert_enabled:
                profile = db.query(PatientProfile).filter(PatientProfile.user_id == patient_id).first()
                if profile:
                    alert_sent = _send_caregiver_sms(profile.caregiver_phone or profile.emergency_contact_phone)
            results.append({"reminder_id": row.id, "medicine_name": row.medicine_name,
                            "dosage": row.dosage, "scheduled_for": scheduled_utc.isoformat(),
                            "status": "missed", "caregiver_alert_enabled": row.caregiver_alert_enabled,
                            "caregiver_alert_sent": alert_sent, "push_sent": push_sent})
        elif last_notified != scheduled_utc:
            row.last_notified_for = scheduled_utc
            notify_user(db, patient_id, "Medication reminder due", "Check your prescribed medication schedule.", "reminders", "medication")
            label = row.medicine_name + ((" · " + row.dosage) if row.dosage else "")
            push_sent = _send_patient_push(db, patient_id, {
                "title": "Medication reminder", "body": label + " — follow your prescribed schedule.",
                "url": "/app/"
            })
            results.append({"reminder_id": row.id, "medicine_name": row.medicine_name,
                            "dosage": row.dosage, "scheduled_for": scheduled_utc.isoformat(),
                            "status": "due", "caregiver_alert_enabled": row.caregiver_alert_enabled,
                            "push_sent": push_sent})
    db.commit()
    return results


@router.get("/push/public-key")
def push_public_key(_: User = Depends(get_current_user)):
    return {"enabled": bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY),
            "public_key": settings.VAPID_PUBLIC_KEY}


@router.post("/push/subscriptions")
def save_push_subscription(payload: PushSubscriptionIn, db: Session = Depends(get_db),
                           user: User = Depends(get_current_user)):
    if not (settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Background push is not configured on this deployment")
    row = db.query(PushSubscription).filter(PushSubscription.endpoint == payload.endpoint).first()
    if row and row.user_id != user.id:
        db.delete(row)
        db.flush()
        row = None
    if row is None:
        row = PushSubscription(user_id=user.id, endpoint=payload.endpoint,
                               p256dh=payload.p256dh, auth=payload.auth)
        db.add(row)
    else:
        row.p256dh, row.auth = payload.p256dh, payload.auth
    db.commit()
    return {"saved": True}


@router.delete("/push/subscriptions")
def remove_push_subscription(payload: PushSubscriptionDelete, db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    db.query(PushSubscription).filter(
        PushSubscription.user_id == user.id, PushSubscription.endpoint == payload.endpoint
    ).delete(synchronize_session=False)
    db.commit()
    return {"removed": True}


@router.get("/cron")
def scheduled_reminder_dispatch(authorization: Optional[str] = Header(None),
                                db: Session = Depends(get_db)):
    """Protected external scheduler entry point. Configure REMINDER_CRON_SECRET before enabling cron."""
    secret = settings.REMINDER_CRON_SECRET
    if not secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Reminder scheduler is not configured")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not supplied or not hmac.compare_digest(supplied, secret):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid scheduler authorization")
    try:
        patient_ids = [row[0] for row in db.query(MedicationReminder.patient_id)
                       .filter(MedicationReminder.is_active.is_(True)).distinct().all()]
        now_utc = datetime.now(timezone.utc)
        results = []
        for patient_id in patient_ids:
            results.extend(_dispatch_due_for_patient(db, patient_id, now_utc))
        purge_expired(db)
        db.commit()
        record_service_check("scheduler_external", "healthy", "Reminder dispatch completed.")
        return {"patients_checked": len(patient_ids), "notifications": len(results), "results": results}
    except Exception:
        db.rollback()
        record_service_check("scheduler_external", "unavailable", "Reminder dispatch failed.")
        raise


def _out(row: MedicationReminder) -> dict:
    data = {column.name: getattr(row, column.name) for column in MedicationReminder.__table__.columns}
    data["days_of_week"] = [int(day) for day in (row.days_of_week or "").split(",") if day != ""]
    return data


@router.post("", response_model=MedicationReminderOut, status_code=status.HTTP_201_CREATED)
def create_reminder(payload: MedicationReminderCreate, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    patient_id = resolve_patient_id(user, payload.patient_id)
    if user.role == "healthcare_worker" and not user_has_permission(db, user, "manage_reminders"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is not allowed to manage medication reminders")
    get_accessible_patient(db, user, patient_id)
    if payload.caregiver_alert_enabled:
        profile = db.query(PatientProfile).filter(PatientProfile.user_id == patient_id).first()
        if not profile or not (profile.caregiver_phone or profile.emergency_contact_phone):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "Add a caregiver or emergency contact phone before enabling caregiver alerts")
    data = payload.model_dump(exclude={"patient_id", "days_of_week"})
    row = MedicationReminder(**data, patient_id=patient_id, created_by_id=user.id,
                              days_of_week=",".join(map(str, payload.days_of_week)))
    db.add(row)
    notify_patient_team(db, row.patient_id, user, "Medication reminder added", "reminders", "medication")
    db.commit()
    db.refresh(row)
    return _out(row)


@router.get("", response_model=List[MedicationReminderOut])
def list_reminders(patient_id: Optional[int] = None, active_only: bool = False,
                   db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)
    query = db.query(MedicationReminder).filter(MedicationReminder.patient_id == pid)
    if active_only:
        query = query.filter(MedicationReminder.is_active.is_(True))
    return [_out(row) for row in query.order_by(MedicationReminder.reminder_time, MedicationReminder.id).all()]


@router.put("/{reminder_id}", response_model=MedicationReminderOut)
def update_reminder(reminder_id: int, payload: MedicationReminderUpdate,
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(MedicationReminder, reminder_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found")
    get_accessible_patient(db, user, row.patient_id)
    data = payload.model_dump(exclude_unset=True)
    if "days_of_week" in data:
        data["days_of_week"] = ",".join(map(str, data["days_of_week"]))
    if data.get("caregiver_alert_enabled"):
        profile = db.query(PatientProfile).filter(PatientProfile.user_id == row.patient_id).first()
        if not profile or not (profile.caregiver_phone or profile.emergency_contact_phone):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "Add a caregiver or emergency contact phone before enabling caregiver alerts")
    for key, value in data.items():
        setattr(row, key, value)
    if row.end_date and row.end_date < row.start_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "end_date cannot be before start_date")
    notify_patient_team(db, row.patient_id, user, "Medication reminder updated", "reminders", "medication")
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(reminder_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(MedicationReminder, reminder_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found")
    get_accessible_patient(db, user, row.patient_id)
    notify_patient_team(db, row.patient_id, user, "Medication reminder removed", "reminders", "medication")
    db.delete(row)
    db.commit()


@router.post("/{reminder_id}/logs", response_model=MedicationDoseLogOut, status_code=status.HTTP_201_CREATED)
def record_dose(reminder_id: int, payload: MedicationDoseLogCreate,
                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(MedicationReminder, reminder_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found")
    get_accessible_patient(db, user, row.patient_id)
    scheduled_for = payload.scheduled_for
    if scheduled_for.tzinfo is None:
        scheduled_for = scheduled_for.replace(tzinfo=timezone.utc)
    else:
        scheduled_for = scheduled_for.astimezone(timezone.utc)
    log = db.query(MedicationReminderLog).filter(
        MedicationReminderLog.reminder_id == row.id,
        MedicationReminderLog.scheduled_for == scheduled_for
    ).first()
    if log is None:
        log = MedicationReminderLog(reminder_id=row.id, patient_id=row.patient_id,
                                    scheduled_for=scheduled_for, status=payload.status,
                                    note=payload.note, recorded_by_id=user.id)
        db.add(log)
    else:
        # One outcome per scheduled occurrence: a patient/staff correction updates the same log.
        log.status, log.note, log.recorded_by_id = payload.status, payload.note, user.id
    if payload.status in ("missed", "skipped"):
        notify_patient_team(db, row.patient_id, user, "Medication dose marked " + payload.status, "reminders", "medication")
    db.commit()
    db.refresh(log)
    return log


@router.get("/{reminder_id}/logs", response_model=List[MedicationDoseLogOut])
def list_dose_logs(reminder_id: int, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    row = db.get(MedicationReminder, reminder_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found")
    get_accessible_patient(db, user, row.patient_id)
    return (db.query(MedicationReminderLog).filter(MedicationReminderLog.reminder_id == row.id)
            .order_by(MedicationReminderLog.scheduled_for.desc()).limit(100).all())


@router.get("/due")
def due_reminders(patient_id: Optional[int] = None, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Authenticated foreground fallback; the protected cron endpoint handles closed-app delivery."""
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)
    return _dispatch_due_for_patient(db, pid, datetime.now(timezone.utc))


@router.get("/emergency")
def emergency_information(patient_id: Optional[int] = None, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    """Return only the emergency details the patient has already saved."""
    pid = resolve_patient_id(user, patient_id)
    patient = get_accessible_patient(db, user, pid)
    profile = db.query(PatientProfile).filter(PatientProfile.user_id == pid).first()
    return {
        "patient_id": patient.id,
        "full_name": patient.full_name,
        "phone": patient.phone,
        "preferred_language": patient.preferred_language,
        "blood_group": profile.blood_group if profile else None,
        "allergies": profile.allergies if profile else None,
        "chronic_conditions": profile.chronic_conditions if profile else None,
        "address": profile.address if profile else None,
        "village": profile.village if profile else None,
        "district": profile.district if profile else None,
        "state": profile.state if profile else None,
        "emergency_contact_name": profile.emergency_contact_name if profile else None,
        "emergency_contact_phone": profile.emergency_contact_phone if profile else None,
        "caregiver_name": profile.caregiver_name if profile else None,
        "caregiver_phone": profile.caregiver_phone if profile else None,
    }
