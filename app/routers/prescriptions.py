from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from ..notifications import notify_patient_team
from ..constants import Role
from ..database import get_db
from ..deps import (
    get_accessible_patient,
    get_current_user,
    get_record_for_user,
    resolve_patient_id,
    validate_document_link,
    user_has_permission,
)
from ..models import Document, DischargeSummary, MedicalReport, Prescription, PrescriptionItem, User
from ..schemas import PrescriptionCreate, PrescriptionOut, PrescriptionUpdate

router = APIRouter(prefix="/prescriptions", tags=["Prescriptions"])


@router.post("", response_model=PrescriptionOut, status_code=status.HTTP_201_CREATED)
def create_prescription(
    payload: PrescriptionCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    patient_id = resolve_patient_id(user, payload.patient_id)
    if user.role == Role.healthcare_worker.value and not user_has_permission(db, user, "manage_prescriptions"):
        from fastapi import HTTPException
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is not allowed to manage prescriptions")
    get_accessible_patient(db, user, patient_id)
    validate_document_link(db, payload.document_id, patient_id)

    data = payload.model_dump(exclude={"items", "patient_id"})
    rx = Prescription(**data, patient_id=patient_id, recorded_by_id=user.id)
    rx.items = [PrescriptionItem(**item.model_dump()) for item in payload.items]
    db.add(rx)
    notify_patient_team(db, patient_id, user, "Prescription added", "prescriptions")
    db.commit()
    db.refresh(rx)
    return rx


@router.get("", response_model=List[PrescriptionOut])
def list_prescriptions(
    patient_id: Optional[int] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)
    return (
        db.query(Prescription)
        .filter(Prescription.patient_id == pid)
        .order_by(Prescription.prescribed_date.desc(), Prescription.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )


@router.get("/{prescription_id}", response_model=PrescriptionOut)
def get_prescription(prescription_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return get_record_for_user(db, Prescription, prescription_id, user)


@router.put("/{prescription_id}", response_model=PrescriptionOut)
def update_prescription(
    prescription_id: int,
    payload: PrescriptionUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rx = get_record_for_user(db, Prescription, prescription_id, user)
    data = payload.model_dump(exclude_unset=True, exclude={"items"})
    if "document_id" in data:
        validate_document_link(db, data["document_id"], rx.patient_id)
    for key, value in data.items():
        setattr(rx, key, value)
    if payload.items is not None:
        rx.items = [PrescriptionItem(**item.model_dump()) for item in payload.items]
    notify_patient_team(db, rx.patient_id, user, "Prescription updated", "prescriptions")
    db.commit()
    db.refresh(rx)
    return rx


@router.delete("/{prescription_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_prescription(prescription_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rx = get_record_for_user(db, Prescription, prescription_id, user)
    linked_document_id = rx.document_id
    db.delete(rx)
    db.flush()

    # Remove the uploaded source file only when no other medical record uses it.
    if linked_document_id is not None:
        document = db.query(Document).filter(Document.id == linked_document_id).first()
        if document is not None:
            shared = any(
                db.query(model.id).filter(model.document_id == linked_document_id).first()
                is not None
                for model in (DischargeSummary, MedicalReport)
            )
            worker_can_delete = (
                user.role != Role.healthcare_worker.value
                or document.uploaded_by_id == user.id
            )
            if not shared and worker_can_delete:
                db.delete(document)

    notify_patient_team(db, rx.patient_id, user, "Prescription removed", "prescriptions")
    db.commit()
