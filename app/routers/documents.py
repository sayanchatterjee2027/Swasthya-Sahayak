import os
import uuid
from io import BytesIO
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..notifications import notify_patient_team
from ..config import settings
from ..constants import ALLOWED_UPLOADS, DocumentType, Role
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, get_record_for_user, resolve_patient_id, user_has_permission
from ..models import DischargeSummary, Document, MedicalReport, Prescription, User
from ..schemas import DocumentOut

router = APIRouter(prefix="/documents", tags=["Document Management"])

MAX_BYTES = settings.MAX_UPLOAD_MB * 1024 * 1024


def _document_out(doc: Document, db: Session) -> dict:
    """Expose a safe audit summary without returning file bytes or storage names."""
    uploader = db.get(User, doc.uploaded_by_id) if doc.uploaded_by_id else None
    data = {
        "id": doc.id, "patient_id": doc.patient_id, "uploaded_by_id": doc.uploaded_by_id,
        "document_type": doc.document_type, "original_filename": doc.original_filename,
        "content_type": doc.content_type, "size_bytes": doc.size_bytes,
        "description": doc.description, "created_at": doc.created_at,
        "uploaded_by_name": uploader.full_name if uploader else "Former account",
        "uploaded_by_role": uploader.role if uploader else None,
    }
    return data


def _signature_ok(ext: str, head: bytes) -> bool:
    """Check file magic bytes so a renamed executable cannot be uploaded as a medical file."""
    if ext == ".pdf":
        return head.startswith(b"%PDF")
    if ext in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return False


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    patient_id: Optional[int] = Form(None),
    document_type: DocumentType = Form(DocumentType.other),
    description: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Store a validated PDF/image directly in PostgreSQL BYTEA (max size set by MAX_UPLOAD_MB)."""
    pid = resolve_patient_id(user, patient_id)
    if user.role == "healthcare_worker" and not user_has_permission(db, user, "upload_patient_documents"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is not allowed to upload patient documents")
    get_accessible_patient(db, user, pid)
    if user.role in (Role.admin.value, Role.healthcare_worker.value) and not (description or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Please describe the purpose of uploading this document")
    description = (description or "").strip() or None

    original_name = os.path.basename(file.filename or "").strip()
    ext = __import__("pathlib").Path(original_name).suffix.lower()
    if ext not in ALLOWED_UPLOADS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"File type not allowed. Allowed: {', '.join(sorted(ALLOWED_UPLOADS))}",
        )
    if file.content_type not in ALLOWED_UPLOADS[ext]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File content type does not match its extension")

    chunks = []
    size = 0
    head = b""
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        if not head:
            head = chunk[:16]
            if not _signature_ok(ext, head):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "File content does not match its type")
        size += len(chunk)
        if size > MAX_BYTES:
            raise HTTPException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                f"File too large (max {settings.MAX_UPLOAD_MB} MB)",
            )
        chunks.append(chunk)

    if size == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Empty file")

    stored_name = f"{uuid.uuid4().hex}{ext}"
    doc = Document(
        patient_id=pid,
        uploaded_by_id=user.id,
        document_type=document_type.value,
        original_filename=original_name[:255],
        stored_filename=stored_name,
        file_data=b"".join(chunks),
        content_type=file.content_type,
        size_bytes=size,
        description=description,
    )
    try:
        db.add(doc)
        notify_patient_team(db, doc.patient_id, user, doc.document_type.replace("_", " ").capitalize() + " file uploaded", "documents")
        db.commit()
        db.refresh(doc)
    except Exception:
        db.rollback()
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Document could not be saved")
    return _document_out(doc, db)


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
    rows = query.order_by(Document.created_at.desc()).offset(skip).limit(limit).all()
    return [_document_out(doc, db) for doc in rows]


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = get_record_for_user(db, Document, document_id, user)
    return _document_out(doc, db)


@router.get("/{document_id}/download")
def download_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = get_record_for_user(db, Document, document_id, user)
    if doc.file_data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File content is unavailable; please upload this document again")
    safe_filename = doc.original_filename.replace('"', "").replace("\r", "").replace("\n", "")
    return StreamingResponse(
        BytesIO(doc.file_data),
        media_type=doc.content_type,
        headers={"Content-Disposition": f'attachment; filename="{safe_filename}"'},
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = get_record_for_user(db, Document, document_id, user)
    if user.role == Role.healthcare_worker.value and doc.uploaded_by_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Workers can only delete documents they uploaded")

    for model in (Prescription, DischargeSummary, MedicalReport):
        db.execute(update(model).where(model.document_id == doc.id).values(document_id=None))
    notify_patient_team(db, doc.patient_id, user, "Medical document removed", "documents")
    db.delete(doc)
    db.commit()
