import re
import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..notifications import notify_admins, notify_user
from ..constants import Role
from ..database import get_db
from ..deps import get_current_user
from ..models import PatientProfile, PatientWorkerLink, PatientRegistrationRequest, User, WorkerProfile, WorkerRegistrationRequest
from ..schemas import PatientRegister, PatientRegistrationRequestCreate, Token, UserDetailOut, UserOut, WorkerRegister, WorkerRegistrationRequestCreate
from ..security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _ensure_unique(db: Session, phone: str, email):
    if db.query(User).filter(User.phone == phone).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Phone number already registered")
    if email and db.query(User).filter(User.email == email.lower()).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")




@router.get("/registration-workers")
def registration_workers(db: Session = Depends(get_db)):
    """Public minimal directory so a patient can choose their responsible worker."""
    rows = (
        db.query(User, WorkerProfile)
        .join(WorkerProfile, WorkerProfile.user_id == User.id)
        .filter(User.role == Role.healthcare_worker.value, User.is_active.is_(True), WorkerProfile.is_verified.is_(True))
        .order_by(User.full_name)
        .all()
    )
    return [{"id": user.id, "name": user.full_name, "facility": profile.facility_name, "village": profile.village, "district": profile.district} for user, profile in rows]


def _ensure_registration_available(db: Session, phone: str, email):
    _ensure_unique(db, phone, email)
    for model in (PatientRegistrationRequest, WorkerRegistrationRequest):
        identity = model.phone == phone
        if email:
            identity = or_(identity, model.email == email.lower())
        if db.query(model).filter(identity, model.status == "pending").first():
            raise HTTPException(status.HTTP_409_CONFLICT, "A registration request for this phone or email is already pending")


@router.post("/patient-registration-requests", status_code=status.HTTP_201_CREATED)
def submit_patient_registration(payload: PatientRegistrationRequestCreate, db: Session = Depends(get_db)):
    """Submit one patient request, visible to the selected verified worker and admin."""
    _ensure_registration_available(db, payload.phone, payload.email)
    worker = db.get(User, payload.worker_id)
    if worker is None or worker.role != Role.healthcare_worker.value or not worker.is_active or not worker.worker_profile or not worker.worker_profile.is_verified:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Please select an available verified Health Worker")
    request = PatientRegistrationRequest(
        full_name=payload.full_name, phone=payload.phone,
        email=payload.email.lower() if payload.email else None,
        hashed_password=hash_password(payload.password),
        preferred_language=payload.preferred_language,
        profile_json=json.dumps(payload.profile.model_dump(mode="json") if payload.profile else {}),
        worker_id=worker.id
    )
    db.add(request)
    notify_admins(db, "New patient registration request", "Review the pending patient registration in Users Authentication.",
                  permission="create_patient_accounts")
    notify_user(db, worker.id, "New patient registration request", "A patient account request is awaiting review.", "patients", "account")
    db.commit()
    return {"detail": "Your request has been sent to " + worker.full_name + " and the administrator. You can sign in once an authorized reviewer approves it.", "request_id": request.id}


@router.post("/worker-registration-requests", status_code=status.HTTP_201_CREATED)
def submit_worker_registration(payload: WorkerRegistrationRequestCreate, db: Session = Depends(get_db)):
    """Accept a healthcare worker request without creating a login account."""
    _ensure_registration_available(db, payload.phone, payload.email)
    request = WorkerRegistrationRequest(
        full_name=payload.full_name, phone=payload.phone,
        email=payload.email.lower() if payload.email else None,
        hashed_password=hash_password(payload.password),
        preferred_language=payload.preferred_language,
        profile_json=json.dumps(payload.profile.model_dump(mode="json") if payload.profile else {})
    )
    db.add(request)
    notify_admins(db, "New health worker registration request", "Review the pending worker registration in Users Authentication.",
                  permission="create_health_worker_accounts")
    db.commit()
    return {"detail": "Your healthcare worker request has been sent to the administrator. You can sign in after approval.", "request_id": request.id}


@router.post("/register/patient", response_model=UserDetailOut, status_code=status.HTTP_201_CREATED)
def register_patient(payload: PatientRegister, db: Session = Depends(get_db)):
    """Patient accounts must be created and assigned by an authorized health worker or admin."""
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Patient self-registration is disabled. Ask your allocated health worker to create your account.")

@router.post("/register/healthcare-worker", response_model=UserDetailOut, status_code=status.HTTP_201_CREATED)
def register_worker(payload: WorkerRegister, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Create a healthcare worker account. Only authenticated admins may use this endpoint."""
    admin = _
    if admin.role != Role.admin.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can create health worker accounts.")
    _ensure_unique(db, payload.phone, payload.email)
    user = User(
        full_name=payload.full_name,
        phone=payload.phone,
        email=payload.email.lower() if payload.email else None,
        hashed_password=hash_password(payload.password),
        role=Role.healthcare_worker.value,
        preferred_language=payload.preferred_language,
    )
    data = payload.profile.model_dump() if payload.profile else {}
    langs = data.pop("languages_spoken", None)
    user.worker_profile = WorkerProfile(
        **data, languages_spoken=",".join(langs) if langs else None, is_verified=False
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """Log in with phone number OR email in the `username` field."""
    identifier = form.username.strip()
    if "@" in identifier:
        user = db.query(User).filter(User.email == identifier.lower()).first()
    else:
        user = db.query(User).filter(User.phone == re.sub(r"[\s\-()]", "", identifier)).first()

    if user is None or not verify_password(form.password, user.hashed_password):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect phone/email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account is deactivated")
    request.state.activity_actor = (user.id, user.role)
    return Token(access_token=create_access_token(user.id, user.role), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserDetailOut)
def me(user: User = Depends(get_current_user)):
    return user
