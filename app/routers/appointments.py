"""Patient appointment requests and care-team coordination."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from ..notifications import notify_admins, notify_patient_team
from ..constants import Role
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, require_roles, user_has_permission
from ..models import Appointment, PatientWorkerLink, User
from ..schemas import AppointmentCreate, AppointmentListOut, AppointmentOut, AppointmentStaffUpdate, AppointmentTime

router = APIRouter(prefix="/appointments", tags=["Appointments"])
OPEN = ("requested", "confirmed")


def now():
    return datetime.now(timezone.utc)


def as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _lock_patient(db: Session, patient_id: int):
    # Serialize competing bookings/reschedules for the same patient on PostgreSQL.
    db.query(User).filter(User.id == patient_id).with_for_update().one()


def _check_slot(db: Session, patient_id: int, scheduled_at: datetime, exclude: Optional[int] = None):
    query = db.query(Appointment).filter(
        Appointment.patient_id == patient_id,
        Appointment.scheduled_at == scheduled_at,
        Appointment.status.in_(OPEN),
    )
    if exclude is not None:
        query = query.filter(Appointment.id != exclude)
    if query.first() is not None:
        raise HTTPException(409, "You already have an open appointment at this time")


def _owned_appointment(db: Session, appointment_id: int, user: User):
    row = (db.query(Appointment).filter(Appointment.id == appointment_id)
           .with_for_update().first())
    if row is None:
        raise HTTPException(404, "Appointment not found")
    get_accessible_patient(db, user, row.patient_id)
    return row


def _save(db: Session, row: Appointment):
    db.commit()
    db.refresh(row)
    return row


@router.get("", response_model=AppointmentListOut)
def list_appointments(skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
                      db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = db.query(Appointment).options(joinedload(Appointment.patient))
    if user.role == Role.patient.value:
        query = query.filter(Appointment.patient_id == user.id)
        can_manage = True
    elif user.role == Role.healthcare_worker.value:
        if not user_has_permission(db, user, "view_assigned_patients"):
            raise HTTPException(403, "You do not have permission to view assigned patients")
        query = query.join(PatientWorkerLink, PatientWorkerLink.patient_id == Appointment.patient_id).filter(
            PatientWorkerLink.worker_id == user.id)
        can_manage = user_has_permission(db, user, "manage_appointments")
    elif user.role == Role.admin.value:
        can_manage = user_has_permission(db, user, "manage_appointments")
    else:
        raise HTTPException(403, "Not allowed")
    rows = query.order_by(Appointment.scheduled_at, Appointment.id).offset(skip).limit(limit).all()
    return AppointmentListOut(items=[AppointmentOut.model_validate(row) for row in rows], can_manage=can_manage)


@router.post("", response_model=AppointmentOut, status_code=201)
def book_appointment(payload: AppointmentCreate, db: Session = Depends(get_db),
                     patient: User = Depends(require_roles(Role.patient))):
    _lock_patient(db, patient.id)
    _check_slot(db, patient.id, payload.scheduled_at)
    row = Appointment(patient_id=patient.id, **payload.model_dump(), status="requested")
    db.add(row)
    notify_admins(db, "Appointment requested", "Check Appointment requests for the updated booking details.",
                  "appointments", "appointments", permission="manage_appointments")
    notify_patient_team(db, row.patient_id, patient, "Appointment requested", "appointments", "appointments", include_actor=True)
    return _save(db, row)


@router.patch("/{appointment_id}/reschedule", response_model=AppointmentOut)
def reschedule_appointment(appointment_id: int, payload: AppointmentTime, db: Session = Depends(get_db),
                           patient: User = Depends(require_roles(Role.patient))):
    _lock_patient(db, patient.id)
    row = _owned_appointment(db, appointment_id, patient)
    if row.status not in OPEN or (row.status == "confirmed" and as_utc(row.scheduled_at) <= now()):
        raise HTTPException(409, "Only pending or future confirmed appointments can be rescheduled")
    if as_utc(row.scheduled_at) == payload.scheduled_at:
        raise HTTPException(400, "Choose a different appointment time")
    _check_slot(db, patient.id, payload.scheduled_at, row.id)
    row.previous_scheduled_at = row.scheduled_at
    row.scheduled_at = payload.scheduled_at
    row.status = "requested"
    row.staff_note = None
    notify_admins(db, "Appointment rescheduled", "Check Appointment requests for the updated booking details.",
                  "appointments", "appointments", permission="manage_appointments")
    notify_patient_team(db, row.patient_id, patient, "Appointment rescheduled", "appointments", "appointments", include_actor=True)
    return _save(db, row)


@router.patch("/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel_appointment(appointment_id: int, db: Session = Depends(get_db),
                       patient: User = Depends(require_roles(Role.patient))):
    row = _owned_appointment(db, appointment_id, patient)
    if row.status not in OPEN or (row.status == "confirmed" and as_utc(row.scheduled_at) <= now()):
        raise HTTPException(409, "This appointment can no longer be cancelled")
    row.status = "cancelled"
    row.staff_note = None
    notify_admins(db, "Appointment cancelled", "Check Appointment requests for the updated booking details.",
                  "appointments", "appointments", permission="manage_appointments")
    notify_patient_team(db, row.patient_id, patient, "Appointment cancelled", "appointments", "appointments", include_actor=True)
    return _save(db, row)


@router.patch("/{appointment_id}/status", response_model=AppointmentOut)
def update_appointment_status(appointment_id: int, payload: AppointmentStaffUpdate,
                              db: Session = Depends(get_db),
                              staff: User = Depends(require_roles(Role.admin, Role.healthcare_worker))):
    if not user_has_permission(db, staff, "manage_appointments"):
        raise HTTPException(403, "You do not have permission to manage appointments")
    row = _owned_appointment(db, appointment_id, staff)
    future = as_utc(row.scheduled_at) > now()
    allowed = ({"confirmed", "declined", "cancelled"} if future else {"declined", "cancelled"}) if row.status == "requested" else (
        {"cancelled"} if future else {"completed", "no_show"}) if row.status == "confirmed" else set()
    if payload.status not in allowed:
        raise HTTPException(409, "This appointment status change is not allowed")
    row.status = payload.status
    row.staff_note = payload.staff_note
    notify_admins(db, "Appointment " + payload.status.replace("_", " "), "Check Appointment requests for the updated status.",
                  "appointments", "appointments", permission="manage_appointments", actor_id=staff.id)
    notify_patient_team(db, row.patient_id, staff, "Appointment " + payload.status.replace("_", " "), "appointments", "appointments", include_actor=True)
    return _save(db, row)
