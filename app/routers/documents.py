import os
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..config import settings
from ..constants import ALLOWED_UPLOADS, DocumentType, Role
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, get_record_for_user, resolve_patient_id
from ..models import DischargeSummary, Document, MedicalReport, Prescription, User
from ..schemas import DocumentOut

router = APIRouter(prefix="/documents", tags=["Document Management"])

MAX_BYTES = settings.MAX_UPLOAD_MB * 1024 * 1024


def _signature_ok(ext: str, head: bytes) -> bool:
    """Check the file's magic bytes so a renamed .exe can't be uploaded as .pdf."""
    if ext == ".pdf":
        return head.startswith(b"%PDF")
    if ext in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return False


def _patient_dir(patient_id: int) -> Path:
    path = Path(settings.UPLOAD_DIR) / str(patient_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    patient_id: Optional[int] = Form(None),
    document_type: DocumentType = Form(DocumentType.other),
    description: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Upload a prescription / discharge summary / report as PDF or image (max size set by MAX_UPLOAD_MB)."""
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)

    original_name = os.path.basename(file.filename or "").strip()
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_UPLOADS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"File type not allowed. Allowed: {', '.join(sorted(ALLOWED_UPLOADS))}",
        )
    if file.content_type not in ALLOWED_UPLOADS[ext]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File content type does not match its extension")

    stored_name = f"{uuid.uuid4().hex}{ext}"
    dest = _patient_dir(pid) / stored_name

    size = 0
    error: Optional[HTTPException] = None
    with open(dest, "wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            if size == 0 and not _signature_ok(ext, chunk[:16]):
                error = HTTPException(status.HTTP_400_BAD_REQUEST, "File content does not match its type")
                break
            size += len(chunk)
            if size > MAX_BYTES:
                error = HTTPException(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"File too large (max {settings.MAX_UPLOAD_MB} MB)"
                )
                break
            out.write(chunk)

    if error is None and size == 0:
        error = HTTPException(status.HTTP_400_BAD_REQUEST, "Empty file")
    if error is not None:
        dest.unlink(missing_ok=True)
        raise error

    doc = Document(
        patient_id=pid,
        uploaded_by_id=user.id,
        document_type=document_type.value,
        original_filename=original_name[:255],
        stored_filename=stored_name,
        content_type=file.content_type,
        size_bytes=size,
        description=description,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


@router.get("", response_model=List[DocumentOut])
def list_documents(
    patient_id: Optional[int] = None,
    document_type: Optional[DocumentType] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)
    query = db.query(Document).filter(Document.patient_id == pid)
    if document_type:
        query = query.filter(Document.document_type == document_type.value)
    return query.order_by(Document.created_at.desc()).offset(skip).limit(limit).all()


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return get_record_for_user(db, Document, document_id, user)


@router.get("/{document_id}/download")
def download_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = get_record_for_user(db, Document, document_id, user)
    path = Path(settings.UPLOAD_DIR) / str(doc.patient_id) / doc.stored_filename
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File is missing from storage")
    return FileResponse(path, media_type=doc.content_type, filename=doc.original_filename)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = get_record_for_user(db, Document, document_id, user)
    if user.role == Role.healthcare_worker.value and doc.uploaded_by_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Workers can only delete documents they uploaded")

    # un-link records that point to this document
    for model in (Prescription, DischargeSummary, MedicalReport):
        db.execute(update(model).where(model.document_id == doc.id).values(document_id=None))

    path = Path(settings.UPLOAD_DIR) / str(doc.patient_id) / doc.stored_filename
    db.delete(doc)
    db.commit()
    path.unlink(missing_ok=True)
