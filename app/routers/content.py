from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..constants import ContentCategory, Role
from ..database import get_db
from ..deps import get_current_user, require_roles
from ..models import HealthContent, User
from ..schemas import ContentCreate, ContentOut, ContentUpdate

router = APIRouter(prefix="/content", tags=["Healthcare Content Repository"])

STAFF = {Role.admin.value, Role.healthcare_worker.value}


def _tags_to_str(tags):
    return ",".join(t.strip() for t in tags if t.strip()) if tags else None


@router.post("", response_model=ContentOut, status_code=status.HTTP_201_CREATED)
def create_content(
    payload: ContentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.admin, Role.healthcare_worker)),
):
    data = payload.model_dump(exclude={"tags"})
    item = HealthContent(**data, tags=_tags_to_str(payload.tags), created_by_id=user.id)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.get("", response_model=List[ContentOut])
def list_content(
    category: Optional[ContentCategory] = None,
    language: Optional[str] = Query(None, description="Language code, e.g. bn, hi, en"),
    q: Optional[str] = Query(None, description="Search in title/body/tags"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = db.query(HealthContent)
    if user.role not in STAFF:
        query = query.filter(HealthContent.is_published.is_(True))
    if category:
        query = query.filter(HealthContent.category == category.value)
    if language:
        query = query.filter(HealthContent.language == language.lower())
    if q:
        like = f"%{q}%"
        query = query.filter(
            HealthContent.title.ilike(like) | HealthContent.body.ilike(like) | HealthContent.tags.ilike(like)
        )
    return query.order_by(HealthContent.created_at.desc()).offset(skip).limit(limit).all()


@router.get("/{content_id}", response_model=ContentOut)
def get_content(content_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = db.get(HealthContent, content_id)
    if item is None or (not item.is_published and user.role not in STAFF):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Content not found")
    return item


def _get_editable(db: Session, content_id: int, user: User) -> HealthContent:
    item = db.get(HealthContent, content_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Content not found")
    if user.role != Role.admin.value and item.created_by_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author or an admin can modify this content")
    return item


@router.put("/{content_id}", response_model=ContentOut)
def update_content(
    content_id: int,
    payload: ContentUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.admin, Role.healthcare_worker)),
):
    item = _get_editable(db, content_id, user)
    data = payload.model_dump(exclude_unset=True)
    if "tags" in data:
        item.tags = _tags_to_str(data.pop("tags"))
    for key, value in data.items():
        if value is None and key in ("title", "body", "category", "language", "is_published"):
            continue
        setattr(item, key, value)
    db.commit()
    db.refresh(item)
    return item


@router.delete("/{content_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_content(
    content_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.admin, Role.healthcare_worker)),
):
    item = _get_editable(db, content_id, user)
    db.delete(item)
    db.commit()
