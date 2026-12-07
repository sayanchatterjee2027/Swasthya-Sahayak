from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, resolve_patient_id
from ..models import MedicationReminder, MedicationReminderLog, PatientProfile, User
from ..schemas import (
    MedicationDoseLogCreate, MedicationDoseLogOut,
    MedicationReminderCreate, MedicationReminderOut, MedicationReminderUpdate,
)

router = APIRouter(prefix="/reminders", tags=["Medication reminders"])


def _out(row: MedicationReminder) -> dict:
    data = {column.name: getattr(row, column.name) for column in MedicationReminder.__table__.columns}
    data["days_of_week"] = [int(day) for day in (row.days_of_week or "").split(",") if day != ""]
    return data


@router.post("", response_model=MedicationReminderOut, status_code=status.HTTP_201_CREATED)
def create_reminder(payload: MedicationReminderCreate, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    patient_id = resolve_patient_id(user, payload.patient_id)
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
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(reminder_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(MedicationReminder, reminder_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found")
    get_accessible_patient(db, user, row.patient_id)
    db.delete(row)
    db.commit()


@router.post("/{reminder_id}/logs", response_model=MedicationDoseLogOut, status_code=status.HTTP_201_CREATED)
def record_dose(reminder_id: int, payload: MedicationDoseLogCreate,
                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(MedicationReminder, reminder_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found")
    get_accessible_patient(db, user, row.patient_id)
    log = MedicationReminderLog(reminder_id=row.id, patient_id=row.patient_id,
                                scheduled_for=payload.scheduled_for, status=payload.status,
                                note=payload.note, recorded_by_id=user.id)
    db.add(log)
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
