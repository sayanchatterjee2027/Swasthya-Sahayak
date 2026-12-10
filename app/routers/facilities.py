"""Curated directory of healthcare facilities entered by authorized staff."""
import httpx

from math import asin, cos, radians, sin, sqrt
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..constants import Role
from ..database import get_db
from ..deps import get_current_user, require_roles
from ..models import HealthcareFacility, User
from ..public_maps import MapLookup, lookup
from ..online_facilities import OnlineFacilitySearch, search_online
from ..config import settings
from ..schemas import HealthcareFacilityCreate, HealthcareFacilityOut, HealthcareFacilityUpdate

router = APIRouter(prefix="/facilities", tags=["Healthcare facility directory"])
STAFF = {Role.admin.value, Role.healthcare_worker.value}


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance between two staff-verified directory coordinates."""
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    value = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(min(1.0, value)))


def _out(row: HealthcareFacility, distance: Optional[float] = None) -> dict:
    data = HealthcareFacilityOut.model_validate(row).model_dump()
    data["distance_km"] = round(distance, 1) if distance is not None else None
    return data


@router.post("", response_model=HealthcareFacilityOut, status_code=status.HTTP_201_CREATED)
def create_facility(payload: HealthcareFacilityCreate, db: Session = Depends(get_db),
                    user: User = Depends(require_roles(Role.admin, Role.healthcare_worker))):
    row = HealthcareFacility(**payload.model_dump(), created_by_id=user.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.get("", response_model=list[HealthcareFacilityOut])
def list_facilities(
    q: Optional[str] = Query(None, max_length=120),
    district: Optional[str] = Query(None, max_length=100),
    state: Optional[str] = Query(None, max_length=100),
    facility_type: Optional[str] = None,
    latitude: Optional[float] = Query(None, ge=-90, le=90),
    longitude: Optional[float] = Query(None, ge=-180, le=180),
    radius_km: float = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if (latitude is None) != (longitude is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Provide both latitude and longitude for distance search")
    query = db.query(HealthcareFacility).filter(HealthcareFacility.is_active.is_(True))
    if district:
        query = query.filter(HealthcareFacility.district.ilike(f"%{district.strip()}%"))
    if state:
        query = query.filter(HealthcareFacility.state.ilike(f"%{state.strip()}%"))
    if facility_type:
        query = query.filter(HealthcareFacility.facility_type == facility_type)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            HealthcareFacility.name.ilike(like)
            | HealthcareFacility.address.ilike(like)
            | HealthcareFacility.village.ilike(like)
            | HealthcareFacility.district.ilike(like)
            | HealthcareFacility.state.ilike(like)
            | HealthcareFacility.pin_code.ilike(like)
            | HealthcareFacility.services.ilike(like)
        )
    rows = query.order_by(HealthcareFacility.name).limit(500).all()
    if latitude is not None and longitude is not None:
        located = []
        for row in rows:
            if row.latitude is None or row.longitude is None:
                continue
            distance = _distance_km(latitude, longitude, row.latitude, row.longitude)
            if distance <= radius_km:
                located.append((distance, row))
        located.sort(key=lambda item: item[0])
        return [_out(row, distance) for distance, row in located]
    return [_out(row) for row in rows]


@router.post("/public-map")
def public_map(payload: MapLookup, _: User = Depends(get_current_user)):
    """Same-origin access to public maps; no credentials are forwarded."""
    try:
        return lookup(payload)
    except (httpx.HTTPError, RuntimeError, ValueError, AttributeError):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Public map search service is temporarily unavailable. Retry shortly.")


@router.post("/online-search")
def online_search(payload: OnlineFacilitySearch, _: User = Depends(get_current_user)):
    """Search public listings on explicit request. Never forward patient records or credentials."""
    if not settings.OPENAI_API_KEY:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "OpenAI web search is not configured on this server.")
    try:
        return {"places": search_online(payload)}
    except (httpx.HTTPError, RuntimeError, ValueError, AttributeError, TypeError):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "OpenAI web search could not complete. Check API access, billing and search model configuration.")


@router.get("/{facility_id}", response_model=HealthcareFacilityOut)
def get_facility(facility_id: int, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    row = db.get(HealthcareFacility, facility_id)
    if row is None or not row.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Healthcare facility not found")
    return _out(row)


def _editable_facility(db: Session, facility_id: int, user: User) -> HealthcareFacility:
    row = db.get(HealthcareFacility, facility_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Healthcare facility not found")
    if user.role != Role.admin.value and row.created_by_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author or an admin can modify this facility")
    return row


@router.put("/{facility_id}", response_model=HealthcareFacilityOut)
def update_facility(facility_id: int, payload: HealthcareFacilityUpdate,
                    db: Session = Depends(get_db),
                    user: User = Depends(require_roles(Role.admin, Role.healthcare_worker))):
    row = _editable_facility(db, facility_id, user)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{facility_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_facility(facility_id: int, db: Session = Depends(get_db),
                        user: User = Depends(require_roles(Role.admin, Role.healthcare_worker))):
    row = _editable_facility(db, facility_id, user)
    row.is_active = False
    db.commit()
