"""Private seven-day notification inbox and read-state controls."""
from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..constants import Role
from ..database import get_db
from ..deps import require_roles, user_has_permission
from ..models import PatientWorkerLink, PortalNotification, User, utcnow
from ..notifications import RETENTION, purge_expired

router = APIRouter(prefix="/notifications", tags=["Notifications"])
portal_user = require_roles(Role.patient, Role.healthcare_worker, Role.admin)


def _visible(db, user):
    query = db.query(PortalNotification).filter(
        PortalNotification.recipient_id == user.id,
        PortalNotification.created_at > utcnow() - RETENTION,
    )
    if user.role == Role.healthcare_worker.value:
        if not user_has_permission(db, user, "view_assigned_patients"):
            return query.filter(PortalNotification.patient_id.is_(None))
        linked = db.query(PatientWorkerLink.patient_id).filter_by(worker_id=user.id)
        query = query.filter(or_(PortalNotification.patient_id.is_(None), PortalNotification.patient_id.in_(linked)))
    return query


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


@router.get("/count")
def unread_count(response: Response, db: Session = Depends(get_db), user: User = Depends(portal_user)):
    response.headers["Cache-Control"] = "no-store"
    return {"unread_count": _visible(db, user).filter(PortalNotification.read_at.is_(None)).count()}


@router.get("")
def inbox(response: Response, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
          unread_only: bool = False, db: Session = Depends(get_db), user: User = Depends(portal_user)):
    response.headers["Cache-Control"] = "no-store"
    # Also remove expired rows on serverless deployments when the inbox is opened.
    if purge_expired(db):
        db.commit()
    query = _visible(db, user)
    unread = query.filter(PortalNotification.read_at.is_(None)).count()
    if unread_only:
        query = query.filter(PortalNotification.read_at.is_(None))
    rows = query.order_by(PortalNotification.created_at.desc(), PortalNotification.id.desc()).offset(skip).limit(limit + 1).all()
    items = []
    for row in rows[:limit]:
        patient = db.get(User, row.patient_id) if row.patient_id else None
        items.append({"id": row.id, "category": row.category, "title": row.title,
                      "message": row.message, "route": row.route, "patient_id": row.patient_id,
                      "patient_name": patient.full_name if patient else None,
                      "created_at": _utc(row.created_at), "expires_at": _utc(row.created_at) + RETENTION,
                      "read": row.read_at is not None})
    return {"items": items, "unread_count": unread, "has_more": len(rows) > limit}


class ReadState(BaseModel):
    read: bool


class ViewedNotifications(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=100)


@router.post("/viewed")
def mark_viewed(payload: ViewedNotifications, db: Session = Depends(get_db), user: User = Depends(portal_user)):
    _visible(db, user).filter(
        PortalNotification.id.in_(payload.ids), PortalNotification.read_at.is_(None)
    ).update({PortalNotification.read_at: utcnow()}, synchronize_session=False)
    db.commit()
    return {"unread_count": _visible(db, user).filter(PortalNotification.read_at.is_(None)).count()}


@router.post("/read-all")
def read_all(db: Session = Depends(get_db), user: User = Depends(portal_user)):
    _visible(db, user).filter(PortalNotification.read_at.is_(None)).update(
        {PortalNotification.read_at: utcnow()}, synchronize_session=False)
    db.commit()
    return {"unread_count": 0}


@router.patch("/{notification_id}/read")
def mark_read(notification_id: int, payload: ReadState, db: Session = Depends(get_db), user: User = Depends(portal_user)):
    row = _visible(db, user).filter(PortalNotification.id == notification_id).first()
    if row is None:
        raise HTTPException(404, "Notification not found or expired")
    row.read_at = utcnow() if payload.read else None
    db.commit()
    return {"read": payload.read}
