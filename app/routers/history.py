from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from ..notifications import notify_patient_team
from ..constants import HistoryType
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, get_record_for_user, resolve_patient_id
from ..models import DischargeSummary, Document, HistoryEntry, MedicalReport, Prescription, User
from ..schemas import HistoryCreate, HistoryOut, TimelineItem

router = APIRouter(prefix="/history", tags=["Patient History"])


@router.post("/entries", response_model=HistoryOut, status_code=status.HTTP_201_CREATED)
def add_history_entry(payload: HistoryCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    pid = resolve_patient_id(user, payload.patient_id)
    get_accessible_patient(db, user, pid)
    entry = HistoryEntry(**payload.model_dump(exclude={"patient_id"}), patient_id=pid, recorded_by_id=user.id)
    db.add(entry)
    notify_patient_team(db, pid, user, "Medical history entry added", "history")
    db.commit()
    db.refresh(entry)
    return entry


@router.get("/entries", response_model=List[HistoryOut])
def list_history_entries(
    patient_id: Optional[int] = None,
    entry_type: Optional[HistoryType] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)
    query = db.query(HistoryEntry).filter(HistoryEntry.patient_id == pid)
    if entry_type:
        query = query.filter(HistoryEntry.entry_type == entry_type.value)
    return query.order_by(HistoryEntry.event_date.desc(), HistoryEntry.id.desc()).offset(skip).limit(limit).all()


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_history_entry(entry_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    entry = get_record_for_user(db, HistoryEntry, entry_id, user)
    notify_patient_team(db, entry.patient_id, user, "Medical history entry removed", "history")
    db.delete(entry)
    db.commit()


@router.get("/timeline", response_model=List[TimelineItem])
def patient_timeline(
    patient_id: Optional[int] = None,
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Everything about a patient in one chronological view (newest first)."""
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)

    items: List[TimelineItem] = []
    for h in db.query(HistoryEntry).filter(HistoryEntry.patient_id == pid):
        items.append(TimelineItem(kind="history", id=h.id, title=f"[{h.entry_type}] {h.title}",
                                  date=h.event_date or h.created_at.date(), summary=h.description))
    for rx in db.query(Prescription).filter(Prescription.patient_id == pid):
        meds = ", ".join(i.medicine_name for i in rx.items) or None
        items.append(TimelineItem(kind="prescription", id=rx.id, title=f"Prescription{' - ' + rx.diagnosis if rx.diagnosis else ''}",
                                  date=rx.prescribed_date, summary=meds))
    for d in db.query(DischargeSummary).filter(DischargeSummary.patient_id == pid):
        items.append(TimelineItem(kind="discharge_summary", id=d.id, title=f"Discharge{' - ' + d.diagnosis if d.diagnosis else ''}",
                                  date=d.discharge_date, summary=d.treatment_summary))
    for r in db.query(MedicalReport).filter(MedicalReport.patient_id == pid):
        items.append(TimelineItem(kind="medical_report", id=r.id, title=f"{r.report_type}: {r.title}",
                                  date=r.report_date, summary=r.summary))
    for doc in db.query(Document).filter(Document.patient_id == pid):
        items.append(TimelineItem(kind="document", id=doc.id, title=f"Uploaded {doc.document_type}: {doc.original_filename}",
                                  date=doc.created_at.date(), summary=doc.description))

    items.sort(key=lambda i: (i.date or date.min, i.id), reverse=True)
    return items[:limit]
