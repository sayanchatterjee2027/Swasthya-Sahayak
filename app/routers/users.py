from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..constants import NATIVE_NAMES, SUPPORTED_LANGUAGES, Role
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, require_roles
from ..models import (
    Document,
    DischargeSummary,
    HealthContent,
    MedicalReport,
    PatientProfile,
    PatientWorkerLink,
    Prescription,
    User,
    WorkerProfile,
)
from ..schemas import (
    AdminCreate,
    AdminUserOut,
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
    db.commit()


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
    query = db.query(User)
    if role:
        query = query.filter(User.role == role.value)
    if q:
        like = f"%{q}%"
        query = query.filter((User.full_name.ilike(like)) | (User.phone.like(like)))
    rows = query.order_by(User.id).offset(skip).limit(limit).all()
    return [AdminUserOut.from_user(u) for u in rows]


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
    db.commit()
    db.refresh(target)
    return target


@router.patch("/admin/workers/{user_id}/verify", response_model=WorkerProfileOut, tags=["Admin"])
def admin_verify_worker(
    user_id: int,
    verified: bool = True,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(Role.admin)),
):
    target = db.get(User, user_id)
    if target is None or target.role != Role.healthcare_worker.value or target.worker_profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Healthcare worker not found")
    target.worker_profile.is_verified = verified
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
