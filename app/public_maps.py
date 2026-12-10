"""Bounded, key-free public place requests via the app server.

Only fixed public endpoints are contacted, never arbitrary URLs or user-supplied
Overpass queries. Location lookups use a small process-local cache.
"""
from math import cos, radians
from threading import Lock
from time import monotonic
from typing import Literal, Optional

import httpx
from pydantic import BaseModel, Field, model_validator

OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter")
PHOTON = "https://photon.komoot.io/api/"
HEADERS = {"User-Agent": "SwasthyaSahayak/1.0 (https://github.com/sayanchatterjee2027/Swasthya-Sahayak)", "Accept": "application/json"}
CACHE: dict = {}
LOCK = Lock()
NAME_PATTERN = "diagnostic|patholog|path[ -]?labs?|medical lab|blood test|blood collection|x[- ]?ray|ultrasound|sonograph|radiolog|imaging cent|scan cent|thyrocare|nursing home|polyclinic|hospital|(^|[[:space:]])lab(s)?([[:space:]]|$)|ডায়াগনস্টিক|প্যাথলজি"


class MapLookup(BaseModel):
    provider: Literal["area", "overpass", "photon"]
    query: str = Field(default="", max_length=120)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    radius: Literal[5, 10, 25] = 10

    @model_validator(mode="after")
    def check_search(self):
        if self.provider == "area" and not self.query.strip():
            raise ValueError("Enter a location")
        if self.provider != "area" and (self.latitude is None or self.longitude is None):
            raise ValueError("Location coordinates are required")
        if self.provider == "photon" and not self.query.strip():
            raise ValueError("Enter a facility search term")
        return self


def bounds(lat, lon, radius):
    dlat = radius / 110.574
    dlon = radius / (111.32 * max(.01, cos(radians(lat))))
    return (max(-180, lon-dlon), max(-90, lat-dlat), min(180, lon+dlon), min(90, lat+dlat))


def overpass_query(lat, lon, radius):
    west, south, east, north = bounds(lat, lon, radius)
    box = f"({south:.6f},{west:.6f},{north:.6f},{east:.6f})"
    # Bounding-box selection is more efficient than a large around/name scan.
    selectors = [
        '["healthcare"~"^(laboratory|sample_collection|medical_imaging|medical_laboratory|diagnostic|radiology|hospital|clinic|doctor)$"]',
        '["amenity"~"^(hospital|clinic|doctors)$"]',
        '["healthcare:speciality"~"clinical_pathology|radiology|blood_check|diagnostic"]',
        f'["name"~"{NAME_PATTERN}",i]["name"!~"computer lab|chemistry lab|physics lab|photographic lab|photo lab|school lab|college lab",i]',
    ]
    return "[out:json][timeout:12];(" + "".join("nwr"+selector+box+";" for selector in selectors) + ");out center;"


def lookup(request: MapLookup):
    # Round approximate search centres, not patient data. Cache only public responses.
    lat = round(request.latitude, 3) if request.latitude is not None else None
    lon = round(request.longitude, 3) if request.longitude is not None else None
    key = (request.provider, request.query.strip().casefold(), lat, lon, request.radius)
    with LOCK:
        entry = CACHE.get(key)
        if entry and monotonic()-entry[0] < 300:
            return entry[1]
    with httpx.Client(headers=HEADERS, timeout=httpx.Timeout(13.0, connect=4.0), follow_redirects=False) as client:
        if request.provider == "overpass":
            data = None
            for url in OVERPASS:
                try:
                    response = client.post(url, data={"data": overpass_query(lat, lon, request.radius)})
                    response.raise_for_status()
                    candidate = response.json()
                    if not isinstance(candidate.get("elements"), list):
                        continue
                    # Keep partial results, but never misrepresent a failed empty query.
                    if candidate.get("remark") and not candidate["elements"]:
                        continue
                    data = {"elements": candidate["elements"], "partial": bool(candidate.get("remark"))}
                    break
                except (httpx.HTTPError, ValueError, AttributeError):
                    continue
            if data is None:
                raise RuntimeError("Both public facility servers are unavailable. Please retry.")
        else:
            params = {"q": request.query.strip(), "limit": 5 if request.provider == "area" else 20, "lang": "en"}
            if request.provider == "photon":
                params.update(lat=lat, lon=lon, bbox=",".join(map(str, bounds(lat, lon, request.radius))))
            response = client.get(PHOTON, params=params)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data.get("features"), list):
                raise RuntimeError("Public place search returned invalid data")
    with LOCK:
        if len(CACHE) >= 128:
            CACHE.pop(next(iter(CACHE)))
        CACHE[key] = (monotonic(), data)
    return data
