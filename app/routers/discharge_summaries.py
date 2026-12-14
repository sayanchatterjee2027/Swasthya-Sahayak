from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..notifications import notify_patient_team
from ..database import get_db
from ..deps import (
    get_accessible_patient,
    get_current_user,
    get_record_for_user,
    resolve_patient_id,
    validate_document_link,
)
from ..models import DischargeSummary, User
from ..schemas import DischargeCreate, DischargeOut, DischargeUpdate

router = APIRouter(prefix="/discharge-summaries", tags=["Discharge Summaries"])


@router.post("", response_model=DischargeOut, status_code=status.HTTP_201_CREATED)
def create_discharge_summary(
    payload: DischargeCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    patient_id = resolve_patient_id(user, payload.patient_id)
    get_accessible_patient(db, user, patient_id)
    validate_document_link(db, payload.document_id, patient_id)
    record = DischargeSummary(
        **payload.model_dump(exclude={"patient_id"}), patient_id=patient_id, recorded_by_id=user.id
    )
    db.add(record)
    notify_patient_team(db, patient_id, user, "Discharge summary added", "discharge")
    db.commit()
    db.refresh(record)
    return record


@router.get("", response_model=List[DischargeOut])
def list_discharge_summaries(
    patient_id: Optional[int] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)
    return (
        db.query(DischargeSummary)
        .filter(DischargeSummary.patient_id == pid)
        .order_by(DischargeSummary.discharge_date.desc(), DischargeSummary.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )


@router.get("/{summary_id}", response_model=DischargeOut)
def get_discharge_summary(summary_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return get_record_for_user(db, DischargeSummary, summary_id, user)


@router.put("/{summary_id}", response_model=DischargeOut)
def update_discharge_summary(
    summary_id: int,
    payload: DischargeUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    record = get_record_for_user(db, DischargeSummary, summary_id, user)
    data = payload.model_dump(exclude_unset=True)
    if "document_id" in data:
        validate_document_link(db, data["document_id"], record.patient_id)
    for key, value in data.items():
        setattr(record, key, value)
    if record.admission_date and record.discharge_date and record.discharge_date < record.admission_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "discharge_date cannot be before admission_date")
    notify_patient_team(db, record.patient_id, user, "Discharge summary updated", "discharge")
    db.commit()
    db.refresh(record)
    return record


@router.delete("/{summary_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_discharge_summary(summary_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    record = get_record_for_user(db, DischargeSummary, summary_id, user)
    db.delete(record)
    notify_patient_team(db, record.patient_id, user, "Discharge summary removed", "discharge")
    db.commit()
