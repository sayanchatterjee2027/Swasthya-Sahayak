"""Patient appointment requests and care-team coordination."""
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from ..notifications import notify_admins, notify_patient_team
from ..constants import Role, WorkerType
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, require_roles, user_has_permission
from ..models import Appointment, AppointmentDoctor, AppointmentSlot, AppointmentSlotBooking, AppointmentDoctorWorker, PatientWorkerLink, User, WorkerProfile
from ..schemas import (AppointmentCreate, AppointmentDoctorInput, AppointmentListOut, AppointmentOut,
                       AppointmentReschedule, AppointmentSlotsInput, AppointmentStaffUpdate)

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


def _commit(db: Session):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This doctor or appointment slot is already registered or reserved. Refresh and try again")


def _save(db: Session, row: Appointment):
    _commit(db)
    db.refresh(row)
    return row


def _eligible_worker(worker):
    return bool(worker and worker.role == Role.healthcare_worker.value and worker.is_active
                and worker.worker_profile and worker.worker_profile.is_verified
                and worker.worker_profile.worker_type == WorkerType.doctor.value)


def _linked_worker(doctor):
    return doctor.worker_link.worker if doctor.worker_link else None


def _doctor_active(doctor):
    return doctor.is_active and (not doctor.worker_link or _eligible_worker(_linked_worker(doctor)))


def _professional_details(doctor):
    worker = _linked_worker(doctor)
    if worker and worker.worker_profile:
        profile = worker.worker_profile
        return worker.full_name, (profile.facility_name or "").strip() or "Facility not specified", profile.registration_number
    return doctor.name, doctor.facility_name, doctor.registration_number


def _sync_worker_doctors(db: Session):
    """Provision stable appointment identities for verified doctors, including
    existing accounts. Read their professional details live, not from a copy.
    """
    ids = (db.query(User.id).join(WorkerProfile, WorkerProfile.user_id == User.id)
           .outerjoin(AppointmentDoctorWorker, AppointmentDoctorWorker.worker_id == User.id)
           .filter(User.role == Role.healthcare_worker.value, User.is_active.is_(True),
                   WorkerProfile.worker_type == WorkerType.doctor.value, WorkerProfile.is_verified.is_(True),
                   AppointmentDoctorWorker.worker_id.is_(None)).order_by(User.id).all())
    if not ids:
        return
    for (worker_id,) in ids:
        try:
            with db.begin_nested():
                worker = db.query(User).filter_by(id=worker_id).with_for_update().first()
                if not _eligible_worker(worker) or db.query(AppointmentDoctorWorker).filter_by(worker_id=worker_id).first():
                    continue
                profile = worker.worker_profile
                facility = (profile.facility_name or "").strip() or "Facility not specified"
                matching = db.query(AppointmentDoctor).filter_by(name=worker.full_name, facility_name=facility).first()
                # Reuse a previously entered provider only when the registration
                # number also establishes the professional identity.
                if (matching and not matching.worker_link and profile.registration_number
                        and matching.registration_number == profile.registration_number):
                    doctor = matching
                else:
                    # The old manual directory has a name/facility uniqueness
                    # constraint. Preserve different providers with the same
                    # name without overwriting either professional record.
                    stored_name = worker.full_name if not matching else f"Worker doctor #{worker.id}"
                    doctor = AppointmentDoctor(name=stored_name, facility_name=facility,
                        specialty="Specialty not specified", registration_number=profile.registration_number,
                        is_active=True, created_by_id=worker.id)
                    db.add(doctor)
                doctor.worker_link = AppointmentDoctorWorker(worker_id=worker.id)
                db.flush()
        except IntegrityError:
            # Another request may already have provisioned the same worker.
            if not db.query(AppointmentDoctorWorker).filter_by(worker_id=worker_id).first():
                raise
    db.commit()


def _reject_linked_duplicate(db: Session, payload: AppointmentDoctorInput):
    """Tell staff to edit linked records instead of recreating their identity."""
    workers = (db.query(User, WorkerProfile)
               .join(WorkerProfile, WorkerProfile.user_id == User.id)
               .join(AppointmentDoctorWorker, AppointmentDoctorWorker.worker_id == User.id)
               .filter(User.role == Role.healthcare_worker.value,
                       func.lower(User.full_name) == payload.name.casefold()).all())
    for _, profile in workers:
        facility = (profile.facility_name or "").strip() or "Facility not specified"
        if facility.casefold() == payload.facility_name.casefold() or (
                payload.registration_number and profile.registration_number == payload.registration_number):
            raise HTTPException(409, "This doctor is already linked to Healthcare Worker Records; edit the linked doctor instead")


def _doctor_owner(doctor):
    return doctor.worker_link.worker_id if doctor.worker_link else doctor.created_by_id


def _doctor_account(user):
    return bool(user.role == Role.healthcare_worker.value and user.worker_profile
                and user.worker_profile.worker_type == WorkerType.doctor.value)


def _can_edit_doctor(db: Session, user: User, doctor: Optional[AppointmentDoctor] = None):
    if doctor is not None and _doctor_account(user) and _linked_worker(doctor) != user:
        return False
    return (user.role in (Role.admin.value, Role.healthcare_worker.value)
            and user_has_permission(db, user, "manage_appointments")
            and (doctor is None or user.role == Role.admin.value or _doctor_owner(doctor) == user.id))


def _doctor(db: Session, doctor_id: int, lock=False):
    query = db.query(AppointmentDoctor).filter(AppointmentDoctor.id == doctor_id)
    row = (query.with_for_update() if lock else query).first()
    if row is None:
        raise HTTPException(404, "Doctor not found")
    return row


def _doctor_payload(doctor, can_manage, count=0, next_slot=None):
    name, facility, registration = _professional_details(doctor)
    worker = _linked_worker(doctor)
    active = _doctor_active(doctor)
    profile = worker.worker_profile if worker else None
    return {"id": doctor.id, "name": name, "facility_name": facility,
            "specialty": doctor.specialty, "qualification": doctor.qualification,
            "address": doctor.address, "registration_number": registration,
            "is_active": active, "accepting_bookings": doctor.is_active,
            "linked_worker": doctor.worker_link is not None,
            "worker_verified": _eligible_worker(worker),
            "languages_spoken": (profile.languages_spoken or "").split(",") if profile and profile.languages_spoken else [],
            "service_area": ", ".join(x for x in (profile.district, profile.state) if x) if profile else None,
            "can_manage": bool(can_manage), "available_slots": count if active else 0,
            "next_available": as_utc(next_slot).isoformat() if active and next_slot else None}


def _slot_payload(slot, booked=False):
    return {"id": slot.id, "doctor_id": slot.doctor_id,
            "starts_at": as_utc(slot.starts_at).isoformat(), "ends_at": as_utc(slot.ends_at).isoformat(),
            "booked": bool(booked)}


@router.get("/doctors")
def list_doctors(mine: bool = False, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if mine and user.role != Role.healthcare_worker.value:
        raise HTTPException(403, "Only healthcare workers can view their own doctor schedule")
    _sync_worker_doctors(db)
    query = db.query(AppointmentDoctor).options(
        joinedload(AppointmentDoctor.worker_link).joinedload(AppointmentDoctorWorker.worker).joinedload(User.worker_profile))
    if mine:
        query = query.filter(AppointmentDoctor.worker_link.has(AppointmentDoctorWorker.worker_id == user.id))
    manager = _can_edit_doctor(db, user)
    availability = {doctor_id: (count, first) for doctor_id, count, first in (
        db.query(AppointmentSlot.doctor_id, func.count(AppointmentSlot.id), func.min(AppointmentSlot.starts_at))
        .outerjoin(AppointmentSlotBooking, AppointmentSlotBooking.slot_id == AppointmentSlot.id)
        .filter(AppointmentSlot.starts_at > now(), AppointmentSlotBooking.slot_id.is_(None))
        .group_by(AppointmentSlot.doctor_id).all())}
    items = []
    for doctor in query.all():
        can_manage = manager and (user.role == Role.admin.value or _doctor_owner(doctor) == user.id)
        if _doctor_account(user):
            can_manage = manager and _linked_worker(doctor) == user
        if not _doctor_active(doctor) and not can_manage and not mine:
            continue
        items.append(_doctor_payload(doctor, can_manage, *availability.get(doctor.id, (0, None))))
    return {"can_manage": bool(manager), "items": sorted(items, key=lambda item: (item["name"].casefold(), item["id"]))}


@router.post("/doctors", status_code=201)
def create_doctor(payload: AppointmentDoctorInput, db: Session = Depends(get_db),
                  user: User = Depends(require_roles(Role.admin, Role.healthcare_worker))):
    if _doctor_account(user) or not _can_edit_doctor(db, user):
        raise HTTPException(403, "You do not have permission to manage doctors")
    _sync_worker_doctors(db)
    _reject_linked_duplicate(db, payload)
    doctor = AppointmentDoctor(**payload.model_dump(), created_by_id=user.id)
    db.add(doctor)
    _commit(db)
    db.refresh(doctor)
    return _doctor_payload(doctor, True)


@router.put("/doctors/{doctor_id}")
def edit_doctor(doctor_id: int, payload: AppointmentDoctorInput, db: Session = Depends(get_db),
                user: User = Depends(require_roles(Role.admin, Role.healthcare_worker))):
    doctor = _doctor(db, doctor_id, lock=True)
    if not _can_edit_doctor(db, user, doctor):
        raise HTTPException(403, "You do not have permission to edit this doctor")
    if not doctor.worker_link:
        _reject_linked_duplicate(db, payload)
    for field, value in payload.model_dump().items():
        if doctor.worker_link and field in ("name", "facility_name", "registration_number"):
            continue  # Professional identity comes from Healthcare Worker Records.
        setattr(doctor, field, value)
    _commit(db)
    return _doctor_payload(doctor, True)


@router.get("/doctors/{doctor_id}/slots")
def list_doctor_slots(doctor_id: int, manage: bool = False, include_booked: bool = False, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    doctor = _doctor(db, doctor_id)
    if manage and not _can_edit_doctor(db, user, doctor):
        raise HTTPException(403, "You do not have permission to manage this doctor's slots")
    if not _doctor_active(doctor) and not manage:
        return []
    query = (db.query(AppointmentSlot, AppointmentSlotBooking.slot_id)
             .outerjoin(AppointmentSlotBooking, AppointmentSlotBooking.slot_id == AppointmentSlot.id)
             .filter(AppointmentSlot.doctor_id == doctor_id, AppointmentSlot.starts_at > now()))
    # Public booking grids may show occupancy, but never patient or reservation details.
    # Keep the available-only default for existing clients.
    if not manage and not include_booked:
        query = query.filter(AppointmentSlotBooking.slot_id.is_(None))
    return [_slot_payload(slot, booked is not None) for slot, booked in query.order_by(AppointmentSlot.starts_at).limit(1000).all()]


@router.post("/doctors/{doctor_id}/slots", status_code=201)
def publish_slots(doctor_id: int, payload: AppointmentSlotsInput, db: Session = Depends(get_db),
                  user: User = Depends(require_roles(Role.admin, Role.healthcare_worker))):
    doctor = _doctor(db, doctor_id, lock=True)
    if not _can_edit_doctor(db, user, doctor):
        raise HTTPException(403, "You do not have permission to manage this doctor's slots")
    if not _doctor_active(doctor):
        raise HTTPException(409, "The doctor must be active and any linked healthcare worker must be verified")
    if db.query(AppointmentSlot).filter(AppointmentSlot.doctor_id == doctor_id,
            AppointmentSlot.starts_at < payload.ends_at, AppointmentSlot.ends_at > payload.starts_at).first():
        raise HTTPException(409, "This time range overlaps an existing appointment slot")
    increment = timedelta(minutes=payload.duration_minutes)
    slots = []
    start = payload.starts_at
    while start < payload.ends_at:
        slot = AppointmentSlot(doctor_id=doctor_id, starts_at=start, ends_at=start + increment)
        db.add(slot)
        slots.append(slot)
        start += increment
    _commit(db)
    return [_slot_payload(slot) for slot in slots]


@router.delete("/doctors/{doctor_id}/slots/{slot_id}", status_code=204)
def remove_slot(doctor_id: int, slot_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_roles(Role.admin, Role.healthcare_worker))):
    doctor = _doctor(db, doctor_id, lock=True)
    if not _can_edit_doctor(db, user, doctor):
        raise HTTPException(403, "You do not have permission to manage this doctor's slots")
    slot = db.query(AppointmentSlot).filter(AppointmentSlot.id == slot_id, AppointmentSlot.doctor_id == doctor_id).with_for_update().first()
    if slot is None:
        raise HTTPException(404, "Slot not found")
    if db.query(AppointmentSlotBooking).filter_by(slot_id=slot_id).first():
        raise HTTPException(409, "A booked slot cannot be removed")
    db.delete(slot)
    _commit(db)


def _available_slot(db: Session, slot_id: int, doctor_id: Optional[int] = None):
    candidate = db.get(AppointmentSlot, slot_id)
    if not candidate:
        raise HTTPException(404, "Appointment slot not found")
    if doctor_id is not None and candidate.doctor_id != doctor_id:
        raise HTTPException(400, "Choose a time for the same doctor")
    doctor = _doctor(db, candidate.doctor_id, lock=True)
    slot = db.query(AppointmentSlot).filter_by(id=slot_id).with_for_update().first()
    if not slot or not _doctor_active(doctor) or as_utc(slot.starts_at) <= now():
        raise HTTPException(409, "This appointment slot is no longer available")
    if db.query(AppointmentSlotBooking).filter_by(slot_id=slot_id).first():
        raise HTTPException(409, "This appointment slot is already reserved")
    return slot


def _check_patient_overlap(db: Session, patient_id: int, slot: AppointmentSlot, exclude: Optional[int] = None):
    query = (db.query(Appointment).join(AppointmentSlotBooking)
             .join(AppointmentSlot, AppointmentSlot.id == AppointmentSlotBooking.slot_id)
             .filter(Appointment.patient_id == patient_id, Appointment.status.in_(OPEN),
                     AppointmentSlot.starts_at < slot.ends_at, AppointmentSlot.ends_at > slot.starts_at))
    if exclude is not None:
        query = query.filter(Appointment.id != exclude)
    if query.first():
        raise HTTPException(409, "You already have an appointment overlapping this time")


@router.get("", response_model=AppointmentListOut)
def list_appointments(skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
                      db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = db.query(Appointment).options(joinedload(Appointment.patient), joinedload(Appointment.slot_booking).joinedload(AppointmentSlotBooking.slot))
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
    slot = _available_slot(db, payload.slot_id)
    _check_slot(db, patient.id, slot.starts_at)
    _check_patient_overlap(db, patient.id, slot)
    doctor_name, facility, _ = _professional_details(slot.doctor)
    row = Appointment(patient_id=patient.id, doctor_name=doctor_name,
                      facility_name=facility, specialty=slot.doctor.specialty,
                      scheduled_at=slot.starts_at, visit_reason=payload.visit_reason, status="requested")
    row.slot_booking = AppointmentSlotBooking(slot=slot)
    db.add(row)
    notify_admins(db, "Appointment requested", "Check Appointment requests for the updated booking details.",
                  "appointments", "appointments", permission="manage_appointments")
    notify_patient_team(db, row.patient_id, patient, "Appointment requested", "appointments", "appointments", include_actor=True)
    return _save(db, row)


@router.patch("/{appointment_id}/reschedule", response_model=AppointmentOut)
def reschedule_appointment(appointment_id: int, payload: AppointmentReschedule, db: Session = Depends(get_db),
                           patient: User = Depends(require_roles(Role.patient))):
    _lock_patient(db, patient.id)
    row = _owned_appointment(db, appointment_id, patient)
    if row.status not in OPEN or (row.status == "confirmed" and as_utc(row.scheduled_at) <= now()):
        raise HTTPException(409, "Only pending or future confirmed appointments can be rescheduled")
    if row.slot_booking is None:
        raise HTTPException(409, "This older request has no published doctor slot. Cancel and book through the doctor directory")
    if row.slot_id == payload.slot_id:
        raise HTTPException(400, "Choose a different appointment time")
    slot = _available_slot(db, payload.slot_id, doctor_id=row.doctor_id)
    _check_slot(db, patient.id, slot.starts_at, row.id)
    _check_patient_overlap(db, patient.id, slot, row.id)
    row.previous_scheduled_at = row.scheduled_at
    row.scheduled_at = slot.starts_at
    row.slot_booking.slot = slot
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
    row.slot_booking = None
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
    if payload.status in ("cancelled", "declined"):
        row.slot_booking = None
    row.staff_note = payload.staff_note
    notify_admins(db, "Appointment " + payload.status.replace("_", " "), "Check Appointment requests for the updated status.",
                  "appointments", "appointments", permission="manage_appointments", actor_id=staff.id)
    notify_patient_team(db, row.patient_id, staff, "Appointment " + payload.status.replace("_", " "), "appointments", "appointments", include_actor=True)
    return _save(db, row)
