from datetime import timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..activity import EVENT_TYPES, PAGE_LABELS, RETENTION_DAYS, device_type, record_activity
from ..constants import Role
from ..database import get_db
from ..deps import get_current_user, require_roles
from ..models import ActivityLog, User, utcnow

router = APIRouter(tags=["Activity logs"])


class PortalEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: Literal["page_view", "logout"]
    page: str | None = None

    @model_validator(mode="after")
    def validate_page(self):
        if self.event == "page_view" and self.page not in PAGE_LABELS:
            raise ValueError("Unknown portal page")
        if self.event == "logout" and self.page is not None:
            raise ValueError("Logout does not accept a page")
        return self


@router.post("/activity/event", status_code=204)
def portal_event(payload: PortalEvent, request: Request, user: User = Depends(get_current_user)):
    action = PAGE_LABELS[payload.page] if payload.event == "page_view" else "Sign out"
    if not record_activity(payload.event, action, (user.id, user.role), device_type(request), 204):
        raise HTTPException(503, "Activity logging temporarily unavailable")
    return Response(status_code=204)


@router.get("/admin/activity-logs")
def activity_logs(
    response: Response,
    days: int = Query(7, ge=1, le=RETENTION_DAYS),
    event: str | None = Query(None),
    role: str | None = Query(None),
    user_id: int | None = Query(None, ge=1),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _admin: User = Depends(require_roles(Role.admin)),
):
    response.headers["Cache-Control"] = "no-store"
    if event is not None and event not in EVENT_TYPES:
        raise HTTPException(422, "Invalid activity type")
    if role is not None and role not in ("anonymous", *(r.value for r in Role)):
        raise HTTPException(422, "Invalid account role")
    criteria = [ActivityLog.occurred_at >= utcnow() - timedelta(days=days)]
    if role is not None:
        criteria.append(ActivityLog.actor_role.is_(None) if role == "anonymous" else ActivityLog.actor_role == role)
    if user_id is not None:
        criteria.append(ActivityLog.actor_id == user_id)
    counts = dict(db.query(ActivityLog.event_type, func.count(ActivityLog.id))
                  .filter(*criteria).group_by(ActivityLog.event_type).all())
    if event is not None:
        criteria.append(ActivityLog.event_type == event)
    total = db.query(func.count(ActivityLog.id)).filter(*criteria).scalar() or 0
    rows = (db.query(ActivityLog, User.full_name)
            .outerjoin(User, User.id == ActivityLog.actor_id).filter(*criteria)
            .order_by(ActivityLog.occurred_at.desc(), ActivityLog.id.desc())
            .offset(offset).limit(limit).all())

    def timestamp(value):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()

    return {
        "total": total, "limit": limit, "offset": offset,
        "retention_days": RETENTION_DAYS, "counts": {k: counts.get(k, 0) for k in EVENT_TYPES},
        "items": [{"id": log.id, "occurred_at": timestamp(log.occurred_at),
                   "event_type": log.event_type, "action": log.action,
                   "actor_id": log.actor_id, "actor_name": name,
                   "actor_role": log.actor_role, "device": log.device,
                   "status_code": log.status_code} for log, name in rows],
    }
