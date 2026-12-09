import re

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from ..constants import Role
from ..database import get_db
from ..deps import get_current_user
from ..models import PatientProfile, PatientWorkerLink, User, WorkerProfile
from ..schemas import PatientRegister, Token, UserDetailOut, UserOut, WorkerRegister
from ..security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _ensure_unique(db: Session, phone: str, email):
    if db.query(User).filter(User.phone == phone).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Phone number already registered")
    if email and db.query(User).filter(User.email == email.lower()).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")


@router.post("/register/patient", response_model=UserDetailOut, status_code=status.HTTP_201_CREATED)
def register_patient(payload: PatientRegister, db: Session = Depends(get_db)):
    """Self-registration for a patient. Phone number is the main identifier (email optional)."""
    _ensure_unique(db, payload.phone, payload.email)
    user = User(
        full_name=payload.full_name,
        phone=payload.phone,
        email=payload.email.lower() if payload.email else None,
        hashed_password=hash_password(payload.password),
        role=Role.patient.value,
        preferred_language=payload.preferred_language,
    )
    profile_data = payload.profile.model_dump() if payload.profile else {}
    user.patient_profile = PatientProfile(**profile_data)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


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
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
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
    return Token(access_token=create_access_token(user.id, user.role), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserDetailOut)
def me(user: User = Depends(get_current_user)):
    return user
