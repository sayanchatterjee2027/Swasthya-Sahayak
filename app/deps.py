from typing import Optional, Type

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from .config import settings
from .constants import Role
from .database import get_db
from .models import BrowserSession, Document, PatientWorkerLink, User, UserPermission, utcnow
from .security import decode_access_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_PREFIX}/auth/login")


def get_current_user(request: Request, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_access_token(token)
        user_id = int(payload["sub"])
        session_id = payload["sid"]
        if not isinstance(session_id, str):
            raise ValueError("Invalid session")
    except (jwt.PyJWTError, KeyError, ValueError):
        raise credentials_error
    user = (
        db.query(User)
        .join(BrowserSession, BrowserSession.user_id == User.id)
        .filter(User.id == user_id, User.is_active.is_(True),
                BrowserSession.id == session_id, BrowserSession.expires_at > utcnow())
        .first()
    )
    if user is None:
        raise credentials_error
    request.state.activity_actor = (user.id, user.role)
    return user


def require_roles(*roles: Role):
    allowed = {r.value for r in roles}

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do this")
        return user

    return checker


def user_has_permission(db: Session, user: User, permission_key: str) -> bool:
    rows = db.query(UserPermission).filter(UserPermission.user_id == user.id).all()
    if not rows:
        return True
    return any(row.permission_key == permission_key and row.enabled for row in rows)


# ---------- patient data access control ----------
def resolve_patient_id(user: User, patient_id: Optional[int]) -> int:
    """Patients default to themselves; staff must say which patient."""
    if not patient_id:
        if user.role == Role.patient.value:
            return user.id
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "patient_id is required")
    return patient_id


def get_accessible_patient(db: Session, user: User, patient_id: int) -> User:
    """Return the patient if `user` may access their records, else raise.

    - admin: any patient
    - patient: only themselves
    - healthcare worker: only patients linked to them
    """
    patient = db.get(User, patient_id)
    if patient is None or patient.role != Role.patient.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found")

    if user.role == Role.admin.value:
        return patient
    if user.role == Role.patient.value:
        if user.id != patient_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only access your own records")
        return patient
    if user.role == Role.healthcare_worker.value:
        if not user_has_permission(db, user, "view_assigned_patients"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account does not have permission to view patient records")
        link = (
            db.query(PatientWorkerLink)
            .filter(PatientWorkerLink.patient_id == patient_id, PatientWorkerLink.worker_id == user.id)
            .first()
        )
        if link is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This patient is not assigned to you")
        return patient
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed")


def get_record_for_user(db: Session, model: Type, record_id: int, user: User):
    """Fetch a patient-owned record (anything with patient_id) and check access."""
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Record not found")
    get_accessible_patient(db, user, record.patient_id)
    return record


def validate_document_link(db: Session, document_id: Optional[int], patient_id: int) -> None:
    if document_id is None:
        return
    doc = db.get(Document, document_id)
    if doc is None or doc.patient_id != patient_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "document_id does not exist for this patient")


def recorder_id(user: User) -> Optional[int]:
    return user.id
