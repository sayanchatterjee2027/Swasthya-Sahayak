from typing import List, Optional
import json
import secrets
import string
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..notifications import notify_admins, notify_user
from ..constants import NATIVE_NAMES, SUPPORTED_LANGUAGES, Role
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, require_roles, user_has_permission
from ..models import (
    ActivityLog,
    BrowserSession,
    Appointment,
    AppointmentDoctorWorker,
    ChatConversation,
    Document,
    HealthcareFacility,
    MedicationReminder,
    DischargeSummary,
    HealthContent,
    MedicalReport,
    PatientProfile,
    PatientWorkerLink,
    PortalNotification,
    Prescription,
    User,
    WorkerProfile,
    UserPermission,
    PasswordResetRequest,
    PatientRegistrationRequest,
    WorkerRegistrationRequest,
)
from ..schemas import (
    AdminCreate,
    AdminUserOut,
    AdminWorkerRecordsOut,
    LanguageUpdate,
    PasswordChange,
    PatientRegister,
    PatientProfileIn,
    PatientProfileOut,
    UserDetailOut,
    UserOut,
    UserUpdate,
    WorkerProfileIn,
    WorkerProfileOut,
    ManagedAccountCreate,
    PermissionUpdate,
    PasswordResetRequestCreate,
)
from ..security import hash_password, verify_password

from sqlalchemy import update

from ..models import HistoryEntry

router = APIRouter(tags=["Users & Profiles"])


# ---------- own account ----------
@router.get("/users/me", response_model=UserDetailOut)
def get_me(user: User = Depends(get_current_user)):
    return user


@router.put("/users/me", response_model=UserDetailOut)
def update_me(payload: UserUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    data = payload.model_dump(exclude_unset=True)
    if "phone" in data and data["phone"] != user.phone:
        if db.query(User).filter(User.phone == data["phone"]).first():
            raise HTTPException(status.HTTP_409_CONFLICT, "Phone number already in use")
    if data.get("email"):
        data["email"] = data["email"].lower()
        if data["email"] != user.email and db.query(User).filter(User.email == data["email"]).first():
            raise HTTPException(status.HTTP_409_CONFLICT, "Email already in use")
    for key, value in data.items():
        if key in ("full_name", "phone", "preferred_language") and value is None:
            continue
        setattr(user, key, value)
    db.commit()
    db.refresh(user)
    return user


@router.get("/languages", tags=["Language Preference"])
def list_languages():
    """Languages a user can choose from."""
    return [
        {"code": code, "name": name, "native": NATIVE_NAMES.get(code)}
        for code, name in SUPPORTED_LANGUAGES.items()
    ]


@router.put("/users/me/language", response_model=UserOut, tags=["Language Preference"])
def set_language(payload: LanguageUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    user.preferred_language = payload.preferred_language
    db.commit()
    db.refresh(user)
    return user


@router.post("/users/me/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(payload: PasswordChange, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not verify_password(payload.current_password, user.hashed_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.hashed_password = hash_password(payload.new_password)
    db.query(BrowserSession).filter_by(user_id=user.id).delete(synchronize_session=False)
    db.commit()


# ---------- patient profile ----------
@router.get("/patients/me/profile", response_model=PatientProfileOut)
def get_my_patient_profile(
    user: User = Depends(require_roles(Role.patient)),
):
    if user.patient_profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Profile not found")
    return user.patient_profile


@router.put("/patients/me/profile", response_model=PatientProfileOut)
def update_my_patient_profile(
    payload: PatientProfileIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.patient)),
):
    return _upsert_patient_profile(db, user, payload)


def _upsert_patient_profile(db: Session, patient: User, payload: PatientProfileIn) -> PatientProfile:
    profile = patient.patient_profile or PatientProfile(user_id=patient.id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, key, value)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


@router.get("/patients/{patient_id}", response_model=UserDetailOut)
def get_patient(
    patient_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    """Patient details. Workers can only see patients assigned to them."""
    return get_accessible_patient(db, user, patient_id)


@router.put("/patients/{patient_id}/profile", response_model=PatientProfileOut)
def update_patient_profile(
    patient_id: int,
    payload: PatientProfileIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    patient = get_accessible_patient(db, user, patient_id)
    return _upsert_patient_profile(db, patient, payload)


# ---------- healthcare worker profile ----------
@router.get("/workers/me/profile", response_model=WorkerProfileOut)
def get_my_worker_profile(user: User = Depends(require_roles(Role.healthcare_worker))):
    if user.worker_profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Profile not found")
    return user.worker_profile


@router.put("/workers/me/profile", response_model=WorkerProfileOut)
def update_my_worker_profile(
    payload: WorkerProfileIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.healthcare_worker)),
):
    profile = user.worker_profile or WorkerProfile(user_id=user.id)
    data = payload.model_dump(exclude_unset=True)
    if "languages_spoken" in data:
        langs = data.pop("languages_spoken")
        profile.languages_spoken = ",".join(langs) if langs else None
    # A worker cannot turn an earlier verification into doctor verification
    # by self-editing their role or medical registration number.
    if profile.is_verified and any(key in data and getattr(profile, key) != data[key]
                                   for key in ("worker_type", "registration_number")):
        profile.is_verified = False
    for key, value in data.items():
        setattr(profile, key, value)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


# ---------- worker-created patient accounts ----------
@router.post("/workers/me/patients", response_model=UserDetailOut, status_code=status.HTTP_201_CREATED)
def worker_create_patient(
    payload: PatientRegister,
    db: Session = Depends(get_db),
    worker: User = Depends(require_roles(Role.healthcare_worker)),
):
    """Create a patient account and automatically assign it to the logged-in worker."""
    if not user_has_permission(db, worker, "create_patient_accounts"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is not allowed to create patient accounts")
    if db.query(User).filter(User.phone == payload.phone).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Phone number already registered")
    email = payload.email.lower() if payload.email else None
    if email and db.query(User).filter(User.email == email).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    patient = User(
        full_name=payload.full_name,
        phone=payload.phone,
        email=email,
        hashed_password=hash_password(payload.password),
        role=Role.patient.value,
        preferred_language=payload.preferred_language,
    )
    patient.patient_profile = PatientProfile(**(payload.profile.model_dump() if payload.profile else {}))
    db.add(patient)
    db.flush()
    db.add(PatientWorkerLink(patient_id=patient.id, worker_id=worker.id))
    notify_user(db, patient.id, "Account created", "Your healthcare worker has created your patient account.", "profile")
    db.commit()
    db.refresh(patient)
    return patient


# ---------- worker <-> patient assignment ----------
@router.get("/workers/me/patients", response_model=List[UserOut])
def my_patients(
    q: Optional[str] = Query(None, description="Search by name or phone"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.healthcare_worker)),
):
    query = (
        db.query(User)
        .join(PatientWorkerLink, PatientWorkerLink.patient_id == User.id)
        .filter(PatientWorkerLink.worker_id == user.id)
    )
    if q:
        like = f"%{q}%"
        query = query.filter((User.full_name.ilike(like)) | (User.phone.like(like)))
    return query.order_by(User.full_name).offset(skip).limit(limit).all()


@router.post("/workers/me/patients/{patient_id}", status_code=status.HTTP_201_CREATED)
def assign_patient_to_me(
    patient_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.healthcare_worker)),
):
    """A healthcare worker adds a patient to their care list."""
    patient = db.get(User, patient_id)
    if patient is None or patient.role != Role.patient.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found")
    exists = (
        db.query(PatientWorkerLink)
        .filter(PatientWorkerLink.patient_id == patient_id, PatientWorkerLink.worker_id == user.id)
        .first()
    )
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "Patient already assigned to you")
    db.add(PatientWorkerLink(patient_id=patient_id, worker_id=user.id))
    notify_user(db, patient_id, "Care team updated", "A healthcare worker has been assigned to your account.", "profile")
    db.commit()
    return {"detail": "Patient assigned"}


@router.delete("/workers/me/patients/{patient_id}", status_code=status.HTTP_204_NO_CONTENT)
def unassign_patient(
    patient_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.healthcare_worker)),
):
    link = (
        db.query(PatientWorkerLink)
        .filter(PatientWorkerLink.patient_id == patient_id, PatientWorkerLink.worker_id == user.id)
        .first()
    )
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assignment not found")
    db.delete(link)
    notify_user(db, patient_id, "Care team updated", "A healthcare worker assignment has been removed.", "profile")
    db.commit()



MANAGED_PERMISSIONS = {"view_own_records","edit_own_profile","upload_own_documents","view_assigned_patients","edit_assigned_patient_profiles","upload_patient_documents","manage_prescriptions","manage_reminders","manage_appointments","create_patient_accounts","create_health_worker_accounts","create_admin_accounts","manage_patient_assignments","verify_health_workers","manage_users","manage_health_content","view_reports","use_ai_assistance","approve_patient_password_resets","approve_staff_password_resets"}
DEFAULT_PERMISSIONS = {
    Role.patient.value: ["view_own_records","edit_own_profile","upload_own_documents","use_ai_assistance"],
    Role.healthcare_worker.value: ["view_own_records","edit_own_profile","view_assigned_patients","edit_assigned_patient_profiles","upload_patient_documents","manage_prescriptions","manage_reminders","manage_appointments","create_patient_accounts","use_ai_assistance"],
    Role.admin.value: sorted(MANAGED_PERMISSIONS),
}

def _effective_permissions(db: Session, user_id: int) -> List[str]:
    rows = db.query(UserPermission).filter(UserPermission.user_id == user_id).all()
    # Preserve the authorization system's existing legacy allow-by-default policy.
    return sorted({row.permission_key for row in rows
                   if row.enabled and row.permission_key in MANAGED_PERMISSIONS}
                  if rows else MANAGED_PERMISSIONS)


@router.get("/users/me/permissions", tags=["Users & Profiles"])
def my_permissions(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Read only: a signed-in user can inspect their own effective grants."""
    return {"permissions": _effective_permissions(db, user.id)}


@router.post("/admin/accounts", response_model=UserOut, status_code=status.HTTP_201_CREATED, tags=["Admin"])
def admin_create_managed_account(payload: ManagedAccountCreate, db: Session = Depends(get_db), admin: User = Depends(require_roles(Role.admin))):
    required_permission = {Role.patient.value: "create_patient_accounts", Role.healthcare_worker.value: "create_health_worker_accounts", Role.admin.value: "create_admin_accounts"}[payload.role] if payload.role in {r.value for r in Role} else "manage_users"
    if not user_has_permission(db, admin, required_permission):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account does not have permission to create this account type")
    if payload.role not in {r.value for r in Role}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose Patient, Health Worker or Admin")
    if db.query(User).filter(User.phone == payload.phone).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Phone number already registered")
    email = payload.email.lower() if payload.email else None
    if email and db.query(User).filter(User.email == email).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    worker = None
    if payload.role == Role.patient.value:
        worker = db.get(User, payload.worker_id) if payload.worker_id else None
        if worker is None or worker.role != Role.healthcare_worker.value or not worker.is_active:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Every patient must be assigned to an active health worker")
    user = User(full_name=payload.full_name, phone=payload.phone, email=email, hashed_password=hash_password(payload.password), role=payload.role, preferred_language=payload.preferred_language)
    if payload.role == Role.healthcare_worker.value:
        user.worker_profile = WorkerProfile(worker_type=payload.worker_type or "other", facility_name=payload.facility_name, is_verified=False)
    if payload.role == Role.patient.value:
        user.patient_profile = PatientProfile()
    db.add(user)
    db.flush()
    if worker:
        db.add(PatientWorkerLink(patient_id=user.id, worker_id=worker.id))
    selected = set(payload.permissions)
    if not selected.issubset(MANAGED_PERMISSIONS):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unknown permission selected")
    for key in MANAGED_PERMISSIONS:
        db.add(UserPermission(user_id=user.id, permission_key=key, enabled=key in selected))
    notify_user(db, user.id, "Account created", "Your portal account is ready.", "profile")
    if worker:
        notify_user(db, worker.id, "Patient assigned", "A patient has been added to your care list.", "patients")
    db.commit()
    db.refresh(user)
    return user

@router.put("/admin/users/{user_id}/permissions", tags=["Admin"])
def admin_update_permissions(user_id: int, payload: PermissionUpdate, db: Session = Depends(get_db), admin: User = Depends(require_roles(Role.admin))):
    if not user_has_permission(db, admin, "manage_users"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to manage user permissions")
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    selected = set(payload.permissions)
    if not selected.issubset(MANAGED_PERMISSIONS):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unknown permission selected")
    existing = {p.permission_key: p for p in db.query(UserPermission).filter(UserPermission.user_id == user_id).all()}
    for key in MANAGED_PERMISSIONS:
        if key in existing:
            existing[key].enabled = key in selected
        else:
            db.add(UserPermission(user_id=user_id, permission_key=key, enabled=key in selected))
    notify_user(db, target.id, "Account permissions updated", "An administrator changed your portal permissions.", "profile")
    db.commit()
    return {"user_id": user_id, "permissions": sorted(selected)}

@router.post("/auth/password-reset-requests", status_code=status.HTTP_201_CREATED, tags=["Authentication"])
def create_password_reset_request(payload: PasswordResetRequestCreate, db: Session = Depends(get_db)):
    identifier = payload.phone_or_email.strip()
    target = db.query(User).filter(User.email == identifier.lower()).first() if "@" in identifier else db.query(User).filter(User.phone == identifier).first()
    if target is None:
        return {"detail": "If the account is eligible, its reset request has been sent to the responsible reviewer."}
    reviewer_id = None
    if target.role == Role.patient.value:
        link = db.query(PatientWorkerLink).filter(PatientWorkerLink.patient_id == target.id).order_by(PatientWorkerLink.id).first()
        if link is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "No health worker is allocated. Contact the administrator.")
        reviewer_id = link.worker_id
    pending = db.query(PasswordResetRequest).filter(PasswordResetRequest.user_id == target.id, PasswordResetRequest.status == "pending").first()
    if not pending:
        db.add(PasswordResetRequest(user_id=target.id, assigned_reviewer_id=reviewer_id))
        if reviewer_id is not None:
            notify_user(db, reviewer_id, "Password reset request", "A patient has requested an account password reset.", "patients")
        else:
            notify_admins(db, "Password reset request", "A staff account needs a password reset. Review it in Users Authentication.")
        db.commit()
    return {"detail": "If the account is eligible, its reset request has been sent to the responsible reviewer."}


def _registration_summary(row, **extra):
    return {"id": row.id, "full_name": row.full_name, "phone": row.phone,
            "email": row.email, "preferred_language": row.preferred_language,
            "created_at": row.created_at.isoformat(), **extra}


def _require_registration_permission(db: Session, reviewer: User, role: Role):
    permission = "create_patient_accounts" if role == Role.patient else "create_health_worker_accounts"
    if not user_has_permission(db, reviewer, permission):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to review these registration requests")


def _pending_registration(db: Session, model, request_id: int):
    row = db.query(model).filter(model.id == request_id, model.status == "pending").with_for_update().first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pending registration request not found")
    return row


def _registration_identity_available(db: Session, request):
    identity = User.phone == request.phone
    if request.email:
        identity = or_(identity, User.email == request.email)
    if db.query(User).filter(identity).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "This phone number or email is already registered")


def _finish_registration(db: Session, request, user: User, worker_id=None):
    try:
        db.add(user)
        db.flush()
        if worker_id is not None:
            db.add(PatientWorkerLink(patient_id=user.id, worker_id=worker_id))
        defaults = set(DEFAULT_PERMISSIONS[user.role])
        for key in MANAGED_PERMISSIONS:
            db.add(UserPermission(user_id=user.id, permission_key=key, enabled=key in defaults))
        request.status = "approved"
        request.hashed_password = ""
        notify_user(db, user.id, "Registration approved", "Your portal account has been approved.", "profile")
        if worker_id is not None:
            notify_user(db, worker_id, "Patient registration approved", "A patient account has been approved and assigned to you.", "patients")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "This account could not be created because the phone or email is already registered")
    db.refresh(user)
    return {"detail": "Account approved and created.", "user": UserOut.model_validate(user)}


def _review_patient_registration(db: Session, request_id: int, reviewer: User, approve: bool):
    _require_registration_permission(db, reviewer, Role.patient)
    request = _pending_registration(db, PatientRegistrationRequest, request_id)
    if reviewer.role == Role.healthcare_worker.value and request.worker_id != reviewer.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pending registration request not found")
    if not approve:
        request.status = "rejected"
        request.hashed_password = ""
        notify_user(db, request.worker_id, "Registration request rejected", "A patient registration request was rejected.", "patients")
        db.commit()
        return {"detail": "Patient registration request rejected."}
    allocated = db.get(User, request.worker_id)
    if (allocated is None or allocated.role != Role.healthcare_worker.value or not allocated.is_active
            or not allocated.worker_profile or not allocated.worker_profile.is_verified):
        raise HTTPException(status.HTTP_409_CONFLICT, "The selected healthcare worker is no longer available")
    _registration_identity_available(db, request)
    profile_data = PatientProfileIn.model_validate(json.loads(request.profile_json or "{}")).model_dump(exclude_unset=True)
    patient = User(full_name=request.full_name, phone=request.phone, email=request.email,
                   hashed_password=request.hashed_password, role=Role.patient.value, preferred_language=request.preferred_language)
    patient.patient_profile = PatientProfile(**profile_data)
    return _finish_registration(db, request, patient, request.worker_id)


@router.get("/workers/me/patient-registration-requests", tags=["Patient registration"])
def worker_patient_registration_requests(db: Session = Depends(get_db), worker: User = Depends(require_roles(Role.healthcare_worker))):
    _require_registration_permission(db, worker, Role.patient)
    rows = db.query(PatientRegistrationRequest).filter(PatientRegistrationRequest.worker_id == worker.id, PatientRegistrationRequest.status == "pending").order_by(PatientRegistrationRequest.created_at).all()
    return [_registration_summary(row) for row in rows]


@router.post("/workers/me/patient-registration-requests/{request_id}/approve", tags=["Patient registration"])
def worker_approve_patient_registration(request_id: int, db: Session = Depends(get_db), worker: User = Depends(require_roles(Role.healthcare_worker))):
    return _review_patient_registration(db, request_id, worker, True)


@router.post("/workers/me/patient-registration-requests/{request_id}/reject", tags=["Patient registration"])
def worker_reject_patient_registration(request_id: int, db: Session = Depends(get_db), worker: User = Depends(require_roles(Role.healthcare_worker))):
    return _review_patient_registration(db, request_id, worker, False)


@router.get("/admin/registration-requests", tags=["Admin"])
def admin_registration_requests(db: Session = Depends(get_db), admin: User = Depends(require_roles(Role.admin))):
    patients, workers = [], []
    if user_has_permission(db, admin, "create_patient_accounts"):
        rows = (db.query(PatientRegistrationRequest, User).join(User, User.id == PatientRegistrationRequest.worker_id)
                .filter(PatientRegistrationRequest.status == "pending").order_by(PatientRegistrationRequest.created_at).all())
        patients = [_registration_summary(row, worker_id=worker.id, worker_name=worker.full_name) for row, worker in rows]
    if user_has_permission(db, admin, "create_health_worker_accounts"):
        rows = db.query(WorkerRegistrationRequest).filter(WorkerRegistrationRequest.status == "pending").order_by(WorkerRegistrationRequest.created_at).all()
        for row in rows:
            profile = WorkerProfileIn.model_validate(json.loads(row.profile_json or "{}"))
            workers.append(_registration_summary(row, worker_type=profile.worker_type,
                facility_name=profile.facility_name, registration_number=profile.registration_number,
                village=profile.village, district=profile.district, state=profile.state))
    return {"patients": patients, "workers": workers}


@router.post("/admin/patient-registration-requests/{request_id}/approve", tags=["Admin"])
def admin_approve_patient_registration(request_id: int, db: Session = Depends(get_db), admin: User = Depends(require_roles(Role.admin))):
    return _review_patient_registration(db, request_id, admin, True)


@router.post("/admin/patient-registration-requests/{request_id}/reject", tags=["Admin"])
def admin_reject_patient_registration(request_id: int, db: Session = Depends(get_db), admin: User = Depends(require_roles(Role.admin))):
    return _review_patient_registration(db, request_id, admin, False)


@router.post("/admin/worker-registration-requests/{request_id}/approve", tags=["Admin"])
def admin_approve_worker_registration(request_id: int, db: Session = Depends(get_db), admin: User = Depends(require_roles(Role.admin))):
    _require_registration_permission(db, admin, Role.healthcare_worker)
    request = _pending_registration(db, WorkerRegistrationRequest, request_id)
    _registration_identity_available(db, request)
    profile = WorkerProfileIn.model_validate(json.loads(request.profile_json or "{}")).model_dump()
    languages = profile.pop("languages_spoken", None)
    worker = User(full_name=request.full_name, phone=request.phone, email=request.email,
                  hashed_password=request.hashed_password, role=Role.healthcare_worker.value, preferred_language=request.preferred_language)
    worker.worker_profile = WorkerProfile(**profile, languages_spoken=",".join(languages) if languages else None, is_verified=False)
    return _finish_registration(db, request, worker)


@router.post("/admin/worker-registration-requests/{request_id}/reject", tags=["Admin"])
def admin_reject_worker_registration(request_id: int, db: Session = Depends(get_db), admin: User = Depends(require_roles(Role.admin))):
    _require_registration_permission(db, admin, Role.healthcare_worker)
    request = _pending_registration(db, WorkerRegistrationRequest, request_id)
    request.status = "rejected"
    request.hashed_password = ""
    db.commit()
    return {"detail": "Healthcare worker registration request rejected."}


@router.get("/workers/me/password-reset-requests", tags=["Password reset"])
def worker_password_reset_requests(db: Session = Depends(get_db), worker: User = Depends(require_roles(Role.healthcare_worker))):
    rows = db.query(PasswordResetRequest).filter(PasswordResetRequest.assigned_reviewer_id == worker.id, PasswordResetRequest.status == "pending").order_by(PasswordResetRequest.created_at).all()
    return [{"id": x.id, "user_id": x.user_id, "name": db.get(User, x.user_id).full_name, "phone": db.get(User, x.user_id).phone, "created_at": x.created_at.isoformat()} for x in rows]

@router.get("/admin/password-reset-requests", tags=["Admin"])
def admin_password_reset_requests(db: Session = Depends(get_db), _: User = Depends(require_roles(Role.admin))):
    rows = db.query(PasswordResetRequest).filter(PasswordResetRequest.status == "pending").order_by(PasswordResetRequest.created_at).all()
    out = []
    for x in rows:
        target = db.get(User, x.user_id)
        if target and target.role in (Role.healthcare_worker.value, Role.admin.value):
            out.append({"id": x.id, "user_id": target.id, "name": target.full_name, "phone": target.phone, "role": target.role, "created_at": x.created_at.isoformat()})
    return out

@router.post("/password-reset-requests/{request_id}/approve", tags=["Password reset"])
def approve_password_reset(request_id: int, db: Session = Depends(get_db), reviewer: User = Depends(get_current_user)):
    row = db.get(PasswordResetRequest, request_id)
    if row is None or row.status != "pending":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pending request not found")
    target = db.get(User, row.user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    allowed = (reviewer.role == Role.healthcare_worker.value and target.role == Role.patient.value and row.assigned_reviewer_id == reviewer.id) or (reviewer.role == Role.admin.value and target.role in (Role.healthcare_worker.value, Role.admin.value))
    if not allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot approve this request")
    alphabet = string.ascii_letters + string.digits
    temporary_password = "T-" + "".join(secrets.choice(alphabet) for _ in range(14)) + "9!"
    target.hashed_password = hash_password(temporary_password)
    db.query(BrowserSession).filter_by(user_id=target.id).delete(synchronize_session=False)
    row.status = "approved"
    row.reviewed_at = datetime.now(timezone.utc)
    notify_user(db, target.id, "Password reset approved", "Your password reset request was approved.", "profile")
    db.commit()
    return {"detail": "Approved. Share the temporary password securely with the account owner.", "temporary_password": temporary_password}

@router.post("/admin/users/{user_id}/assign-worker", tags=["Admin"])
def admin_reassign_patient(user_id: int, worker_id: int, db: Session = Depends(get_db), admin: User = Depends(require_roles(Role.admin))):
    if not user_has_permission(db, admin, "manage_patient_assignments"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to manage patient allocations")
    patient, worker = db.get(User, user_id), db.get(User, worker_id)
    if patient is None or patient.role != Role.patient.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found")
    if worker is None or worker.role != Role.healthcare_worker.value or not worker.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active health worker not found")
    previous = db.query(PatientWorkerLink).filter_by(patient_id=user_id).all()
    if len(previous) == 1 and previous[0].worker_id == worker_id:
        return {"detail": "Patient already assigned to this healthcare worker"}
    for link in previous:
        if link.worker_id != worker_id:
            notify_user(db, link.worker_id, "Care list updated", "A patient assignment has been removed.", "patients")
            db.delete(link)
    db.flush()
    if not any(link.worker_id == worker_id for link in previous):
        db.add(PatientWorkerLink(patient_id=user_id, worker_id=worker_id))
    notify_user(db, user_id, "Care team updated", "Your healthcare worker allocation has changed.", "profile")
    notify_user(db, worker_id, "Patient assigned", "A patient has been added to your care list.", "patients")
    db.commit()
    return {"detail": "Patient allocation updated"}

# ---------- admin ----------
@router.get("/admin/users", response_model=List[AdminUserOut], tags=["Admin"])
def admin_list_users(
    role: Optional[Role] = None,
    q: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(Role.admin)),
):
    query = db.query(User).options(selectinload(User.worker_profile))
    if role:
        query = query.filter(User.role == role.value)
    if q:
        like = f"%{q}%"
        query = query.filter((User.full_name.ilike(like)) | (User.phone.like(like)))
    rows = query.order_by(User.id).offset(skip).limit(limit).all()
    patient_ids = [u.id for u in rows if u.role == Role.patient.value]
    links = (db.query(PatientWorkerLink, User.full_name, User.is_active)
             .join(User, User.id == PatientWorkerLink.worker_id)
             .filter(PatientWorkerLink.patient_id.in_(patient_ids))
             .order_by(PatientWorkerLink.id).all() if patient_ids else [])
    worker_by_patient = {link.patient_id: {"worker_id": link.worker_id, "worker_name": name,
                                           "worker_is_active": active} for link, name, active in links}
    return [AdminUserOut.from_user(u).model_copy(update=worker_by_patient.get(u.id, {})) for u in rows]


@router.get("/admin/workers/{worker_id}/records", response_model=AdminWorkerRecordsOut, tags=["Admin"])
def admin_worker_records(
    worker_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles(Role.admin)),
):
    worker = db.get(User, worker_id)
    if worker is None or worker.role != Role.healthcare_worker.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Healthcare worker not found")
    patients = (db.query(User)
                .join(PatientWorkerLink, PatientWorkerLink.patient_id == User.id)
                .filter(PatientWorkerLink.worker_id == worker_id, User.role == Role.patient.value)
                .order_by(User.full_name, User.id).all())
    can_edit = user_has_permission(db, admin, "manage_users")
    permissions = None
    if can_edit:
        permissions = _effective_permissions(db, worker_id)
    return AdminWorkerRecordsOut(worker=UserDetailOut.model_validate(worker),
                                 patients=[UserOut.model_validate(patient) for patient in patients],
                                 permissions=permissions, can_edit_permissions=can_edit)


@router.patch("/admin/users/{user_id}/active", response_model=UserOut, tags=["Admin"])
def admin_set_active(
    user_id: int,
    is_active: bool,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles(Role.admin)),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == admin.id and not is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate yourself")
    target.is_active = is_active
    if not is_active:
        db.query(BrowserSession).filter_by(user_id=target.id).delete(synchronize_session=False)
    notify_user(db, target.id, "Account status updated", "Your portal account status has changed.", "profile")
    db.commit()
    db.refresh(target)
    return target


@router.patch("/admin/workers/{user_id}/verify", response_model=WorkerProfileOut, tags=["Admin"])
def admin_verify_worker(
    user_id: int,
    verified: bool = True,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles(Role.admin)),
):
    if not user_has_permission(db, admin, "verify_health_workers"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to verify Health Workers")
    target = db.get(User, user_id)
    if target is None or target.role != Role.healthcare_worker.value or target.worker_profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Healthcare worker not found")
    target.worker_profile.is_verified = verified
    notify_user(db, user_id, "Verification status updated", "Your healthcare worker verification status has changed.", "profile")
    db.commit()
    db.refresh(target.worker_profile)
    return target.worker_profile


@router.post("/admin/workers/{worker_id}/patients/{patient_id}", status_code=status.HTTP_201_CREATED, tags=["Admin"])
def admin_assign_patient(
    worker_id: int,
    patient_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(Role.admin)),
):
    worker = db.get(User, worker_id)
    patient = db.get(User, patient_id)
    if worker is None or worker.role != Role.healthcare_worker.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Healthcare worker not found")
    if patient is None or patient.role != Role.patient.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found")
    exists = (
        db.query(PatientWorkerLink)
        .filter(PatientWorkerLink.patient_id == patient_id, PatientWorkerLink.worker_id == worker_id)
        .first()
    )
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "Already assigned")
    db.add(PatientWorkerLink(patient_id=patient_id, worker_id=worker_id))
    notify_user(db, patient_id, "Care team updated", "A healthcare worker has been assigned to your account.", "profile")
    notify_user(db, worker_id, "Patient assigned", "A patient has been added to your care list.", "patients")
    db.commit()
    return {"detail": "Patient assigned to worker"}


@router.post("/admin/admins", response_model=UserOut, status_code=status.HTTP_201_CREATED, tags=["Admin"])
def admin_create_admin(
    payload: AdminCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(Role.admin)),
):
    """Create another admin account. Only a logged-in admin can do this."""
    if db.query(User).filter(User.phone == payload.phone).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Phone number already registered")
    email = payload.email.lower() if payload.email else None
    if email and db.query(User).filter(User.email == email).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(
        full_name=payload.full_name,
        phone=payload.phone,
        email=email,
        hashed_password=hash_password(payload.password),
        role=Role.admin.value,
        preferred_language=payload.preferred_language,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.delete("/admin/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Admin"])
def admin_delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles(Role.admin)),
):
    """Permanently delete a user and everything that belongs to them. Admins only."""
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot delete your own account")

    # Records that belong to this user as a patient (prescription items go with their prescription).
    for model in (Prescription, DischargeSummary, MedicalReport, HistoryEntry, Document):
        for row in db.query(model).filter(model.patient_id == user_id).all():
            db.delete(row)
        db.flush()
    # Keep other people's records, only forget who recorded or uploaded them.
    for model, col in (
        (Prescription, "recorded_by_id"),
        (DischargeSummary, "recorded_by_id"),
        (MedicalReport, "recorded_by_id"),
        (HistoryEntry, "recorded_by_id"),
        (Document, "uploaded_by_id"),
        (HealthContent, "created_by_id"),
    ):
        db.execute(update(model).where(getattr(model, col) == user_id).values({col: None}))
    db.query(PatientWorkerLink).filter(
        (PatientWorkerLink.patient_id == user_id) | (PatientWorkerLink.worker_id == user_id)
    ).delete(synchronize_session=False)

    db.query(PortalNotification).filter(
        (PortalNotification.recipient_id == user_id) | (PortalNotification.patient_id == user_id)
    ).delete(synchronize_session=False)
    db.query(AppointmentDoctorWorker).filter_by(worker_id=user_id).update({"worker_id": None}, synchronize_session=False)
    db.query(ActivityLog).filter_by(actor_id=user_id).update({"actor_id": None}, synchronize_session=False)
    db.delete(target)
    db.commit()


@router.get("/admin/stats", tags=["Admin"])
def admin_stats(db: Session = Depends(get_db), _: User = Depends(require_roles(Role.admin))):
    """Basic counts for the admin portal dashboard."""
    by_role = dict(db.query(User.role, func.count(User.id)).group_by(User.role).all())
    return {
        "users": {
            "patients": by_role.get(Role.patient.value, 0),
            "healthcare_workers": by_role.get(Role.healthcare_worker.value, 0),
            "admins": by_role.get(Role.admin.value, 0),
        },
        "prescriptions": db.query(func.count(Prescription.id)).scalar(),
        "discharge_summaries": db.query(func.count(DischargeSummary.id)).scalar(),
        "medical_reports": db.query(func.count(MedicalReport.id)).scalar(),
        "documents": db.query(func.count(Document.id)).scalar(),
        "health_content": db.query(func.count(HealthContent.id)).scalar(),
        "patients_by_language": dict(
            db.query(User.preferred_language, func.count(User.id))
            .filter(User.role == Role.patient.value)
            .group_by(User.preferred_language)
            .all()
        ),
    }

@router.get("/admin/dashboard", tags=["Admin"])
def admin_dashboard(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles(Role.admin)),
):
    """Aggregate dashboard data, without loading every patient's clinical records."""
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    patient_role, worker_role = Role.patient.value, Role.healthcare_worker.value

    def count(model, *criteria):
        return db.query(func.count(model.id)).filter(*criteria).scalar() or 0

    def group(model, column, *criteria):
        return dict(db.query(column, func.count(model.id)).filter(*criteria).group_by(column).all())

    patients = count(User, User.role == patient_role)
    workers = count(User, User.role == worker_role)
    active_patients = count(User, User.role == patient_role, User.is_active.is_(True))
    active_workers = count(User, User.role == worker_role, User.is_active.is_(True))
    allocated = (db.query(func.count(func.distinct(PatientWorkerLink.patient_id)))
                 .join(User, User.id == PatientWorkerLink.patient_id)
                 .filter(User.role == patient_role).scalar() or 0)
    worker_types = {str(kind or "other"): amount for kind, amount in
                    db.query(WorkerProfile.worker_type, func.count(User.id))
                    .select_from(User).outerjoin(WorkerProfile, WorkerProfile.user_id == User.id)
                    .filter(User.role == worker_role).group_by(WorkerProfile.worker_type).all()}
    # Profiles without a worker type and explicitly "other" are grouped together.
    worker_types["other"] = workers - sum(v for k, v in worker_types.items() if k != "other")
    verified = (db.query(func.count(User.id)).join(WorkerProfile, WorkerProfile.user_id == User.id)
                .filter(User.role == worker_role, WorkerProfile.is_verified.is_(True)).scalar() or 0)
    record_models = {
        "prescriptions": Prescription, "medical_reports": MedicalReport,
        "discharge_summaries": DischargeSummary, "documents": Document,
        "reminders": MedicationReminder, "health_content": HealthContent,
        "ai_conversations": ChatConversation,
    }
    totals = {key: count(model) for key, model in record_models.items()}
    activity = {key: count(model, model.created_at >= since, model.created_at <= now)
                for key, model in record_models.items()}
    activity.update(
        patients=count(User, User.role == patient_role, User.created_at >= since, User.created_at <= now),
        workers=count(User, User.role == worker_role, User.created_at >= since, User.created_at <= now),
        appointments=count(Appointment, Appointment.created_at >= since, Appointment.created_at <= now),
    )
    appointments = group(Appointment, Appointment.status)
    # Match the review endpoints. Patient resets belong to the assigned worker.
    staff_ids = db.query(User.id).filter(User.role.in_([worker_role, Role.admin.value]))
    pending = {
        "patient_signups": count(PatientRegistrationRequest, PatientRegistrationRequest.status == "pending")
        if user_has_permission(db, admin, "create_patient_accounts") else 0,
        "worker_signups": count(WorkerRegistrationRequest, WorkerRegistrationRequest.status == "pending")
        if user_has_permission(db, admin, "create_health_worker_accounts") else 0,
        "worker_verification": workers - verified if user_has_permission(db, admin, "verify_health_workers") else 0,
        "password_resets": count(PasswordResetRequest, PasswordResetRequest.status == "pending",
                                 PasswordResetRequest.user_id.in_(staff_ids)),
        "appointment_requests": appointments.get("requested", 0) if user_has_permission(db, admin, "manage_appointments") else 0,
    }
    # These are profile completeness indicators, not clinical assessments.
    profiles = db.query(PatientProfile).join(User, User.id == PatientProfile.user_id).filter(User.role == patient_role)
    with_conditions = profiles.filter(func.length(func.trim(PatientProfile.chronic_conditions)) > 0).count()
    with_allergies = profiles.filter(func.length(func.trim(PatientProfile.allergies)) > 0).count()
    with_emergency = profiles.filter(func.length(func.trim(PatientProfile.emergency_contact_phone)) > 0).count()
    condition_counts = {}
    for raw, amount in profiles.with_entities(PatientProfile.chronic_conditions, func.count(PatientProfile.id)).group_by(PatientProfile.chronic_conditions).all():
        if not raw:
            continue
        unique = {" ".join(part.split()).casefold() for part in raw.replace(";", ",").replace("\n", ",").split(",") if part.strip()}
        for condition in unique:
            condition_counts[condition] = condition_counts.get(condition, 0) + amount

    def recent(role):
        rows = (db.query(User.id, User.full_name, User.is_active, User.preferred_language,
                         User.created_at, WorkerProfile.worker_type, WorkerProfile.is_verified)
                .outerjoin(WorkerProfile, WorkerProfile.user_id == User.id)
                .filter(User.role == role).order_by(User.created_at.desc(), User.id.desc()).limit(5).all())
        return [{"id": row.id, "name": row.full_name, "active": row.is_active,
                 "language": row.preferred_language, "created_at": row.created_at,
                 "worker_type": row.worker_type, "verified": row.is_verified} for row in rows]

    return {
        "generated_at": now, "days": days, "since": since,
        "patients": {"total": patients, "active": active_patients, "allocated": allocated,
                     "unallocated": patients - allocated, "with_conditions": with_conditions,
                     "with_allergies": with_allergies, "with_emergency_contact": with_emergency},
        "workers": {"total": workers, "active": active_workers, "verified": verified, "by_type": worker_types},
        "appointments": {"total": sum(appointments.values()), "by_status": appointments,
                         "upcoming_confirmed": count(Appointment, Appointment.status == "confirmed", Appointment.scheduled_at >= now)},
        "facilities": {"active": count(HealthcareFacility, HealthcareFacility.is_active.is_(True)),
                       "diagnostic_centres": count(HealthcareFacility, HealthcareFacility.is_active.is_(True),
                                                   HealthcareFacility.facility_type == "diagnostic_center")},
        "records": totals, "pending": pending, "activity": activity,
        "languages": group(User, User.preferred_language, User.role == patient_role),
        "conditions": dict(sorted(condition_counts.items(), key=lambda x: (-x[1], x[0]))[:6]),
        "recent_patients": recent(patient_role), "recent_workers": recent(worker_role),
    }
