from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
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
from ..models import MedicalReport, User
from ..schemas import ReportCreate, ReportOut, ReportUpdate

router = APIRouter(prefix="/medical-reports", tags=["Medical Reports"])


@router.post("", response_model=ReportOut, status_code=status.HTTP_201_CREATED)
def create_report(payload: ReportCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    patient_id = resolve_patient_id(user, payload.patient_id)
    get_accessible_patient(db, user, patient_id)
    validate_document_link(db, payload.document_id, patient_id)
    record = MedicalReport(**payload.model_dump(exclude={"patient_id"}), patient_id=patient_id, recorded_by_id=user.id)
    db.add(record)
    notify_patient_team(db, patient_id, user, "Medical report added", "reports")
    db.commit()
    db.refresh(record)
    return record


@router.get("", response_model=List[ReportOut])
def list_reports(
    patient_id: Optional[int] = None,
    report_type: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)
    query = db.query(MedicalReport).filter(MedicalReport.patient_id == pid)
    if report_type:
        query = query.filter(MedicalReport.report_type.ilike(report_type))
    return query.order_by(MedicalReport.report_date.desc(), MedicalReport.id.desc()).offset(skip).limit(limit).all()


@router.get("/{report_id}", response_model=ReportOut)
def get_report(report_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return get_record_for_user(db, MedicalReport, report_id, user)


@router.put("/{report_id}", response_model=ReportOut)
def update_report(
    report_id: int, payload: ReportUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    record = get_record_for_user(db, MedicalReport, report_id, user)
    data = payload.model_dump(exclude_unset=True)
    if "document_id" in data:
        validate_document_link(db, data["document_id"], record.patient_id)
    for key, value in data.items():
        if value is None and key in ("report_type", "title", "report_date", "original_language"):
            continue  # required columns cannot be nulled
        setattr(record, key, value)
    notify_patient_team(db, record.patient_id, user, "Medical report updated", "reports")
    db.commit()
    db.refresh(record)
    return record


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(report_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    record = get_record_for_user(db, MedicalReport, report_id, user)
    db.delete(record)
    notify_patient_team(db, record.patient_id, user, "Medical report removed", "reports")
    db.commit()
