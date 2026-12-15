"""Remembered device sessions for the same-origin PWA."""
import hashlib
import secrets
from datetime import timedelta
from uuid import uuid4

import jwt
from fastapi import HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from .config import settings
from .models import BrowserSession, User, utcnow
from .security import decode_access_token

COOKIE_NAME = "swasthya_session"
COOKIE_PATH = settings.API_PREFIX + "/auth"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver"}


def secure_cookie(request: Request) -> bool:
    # Require HTTPS for deployed hosts, even behind a TLS-terminating proxy.
    return request.url.scheme == "https" or request.url.hostname not in LOCAL_HOSTS


def require_same_origin(request: Request) -> None:
    """Prevent cross-origin browser login, refresh, and logout requests."""
    site = request.headers.get("sec-fetch-site")
    origin = request.headers.get("origin")
    scheme = "https" if secure_cookie(request) else request.url.scheme
    if (site and site not in {"same-origin", "none"}) or (
        origin and origin != f"{scheme}://{request.url.netloc}"
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cross-origin session request blocked")


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def create_session(db: Session, user: User, remember_me: bool) -> tuple[BrowserSession, str, int | None]:
    now = utcnow()
    duration = (
        timedelta(days=settings.REMEMBERED_SESSION_DAYS)
        if remember_me else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    # Remove expired sessions for this account during sign-in.
    db.query(BrowserSession).filter(
        BrowserSession.user_id == user.id, BrowserSession.expires_at <= now
    ).delete(synchronize_session=False)
    secret = secrets.token_urlsafe(32)
    row = BrowserSession(
        id=str(uuid4()), user_id=user.id, token_hash=digest(secret),
        expires_at=now + duration,
    )
    db.add(row)
    db.commit()
    return row, secret, int(duration.total_seconds()) if remember_me else None


def set_session_cookie(response: Response, request: Request, secret: str, max_age: int | None) -> None:
    response.set_cookie(
        COOKIE_NAME, secret, max_age=max_age, path=COOKIE_PATH,
        httponly=True, secure=secure_cookie(request), samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"


def clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        COOKIE_NAME, path=COOKIE_PATH, httponly=True,
        secure=secure_cookie(request), samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"


def session_from_cookie(db: Session, request: Request) -> BrowserSession | None:
    secret = request.cookies.get(COOKIE_NAME)
    if not secret or len(secret) != 43:
        return None
    return db.query(BrowserSession).filter_by(token_hash=digest(secret)).first()


def bearer_session(request: Request) -> tuple[str, int] | None:
    """Verify even expired access tokens, solely to match or revoke their session."""
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    try:
        claims = decode_access_token(auth[7:], allow_expired=True)
        if not isinstance(claims["sid"], str):
            return None
        return claims["sid"], int(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        return None
