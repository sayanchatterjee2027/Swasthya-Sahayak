import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .activity import activity_middleware
from .system_monitoring import database_health, monitoring_middleware
from .config import settings
from .constants import Role
from .database import Base, SessionLocal, engine
from .models import ChatConversation, ChatMessage, PatientProfile, User  # noqa: F401  (imports register all models)
from .routers import (
    activity,
    system_monitoring,
    appointments,
    notifications,
    auth,
    content,
    discharge_summaries,
    documents,
    history,
    medical_reports,
    prescriptions,
    reminders,
    facilities,
    users,
)
from .routers import ai as ai_router
from .routers import chats as chats_router
from .security import hash_password


ON_VERCEL = os.getenv("VERCEL") == "1"
DEFAULT_DATABASE_URL = "postgresql+psycopg2://postgres:postgres@localhost:5432/healthcare"
DATABASE_CONFIGURED = (
    bool(settings.DATABASE_URL)
    and settings.DATABASE_URL != DEFAULT_DATABASE_URL
    and "localhost" not in settings.DATABASE_URL
    and "127.0.0.1" not in settings.DATABASE_URL
)


def _seed_admin() -> None:
    if not (settings.FIRST_ADMIN_PHONE and settings.FIRST_ADMIN_PASSWORD):
        return
    with SessionLocal() as db:
        if db.query(User).filter(User.role == Role.admin.value).first():
            return
        db.add(
            User(
                full_name=settings.FIRST_ADMIN_NAME,
                phone=settings.FIRST_ADMIN_PHONE,
                email=settings.FIRST_ADMIN_EMAIL,
                hashed_password=hash_password(settings.FIRST_ADMIN_PASSWORD),
                role=Role.admin.value,
                preferred_language="en",
            )
        )
        db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    reminder_scheduler = None
    if ON_VERCEL:
        # Vercel's filesystem is ephemeral. Use it only for temporary upload
        # processing; configure durable object storage before relying on files.
        Path("/tmp/swasthya-uploads").mkdir(parents=True, exist_ok=True)
        if DATABASE_CONFIGURED:
            Base.metadata.create_all(bind=engine)
            _seed_admin()
    else:
        Base.metadata.create_all(bind=engine)
        Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
        _seed_admin()
    if not ON_VERCEL:
        from .reminder_scheduler import start_reminder_scheduler
        reminder_scheduler = start_reminder_scheduler()
    try:
        yield
    finally:
        if reminder_scheduler is not None:
            reminder_scheduler.shutdown(wait=False)


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="AI-Driven Healthcare Assistance Platform with multilingual medical support",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten for production
    allow_methods=["*"],
    allow_headers=["*"],
)

app.middleware("http")(activity_middleware)
app.middleware("http")(monitoring_middleware)

for r in (
    activity.router,
    system_monitoring.router,
    auth.router,
    appointments.router,
    notifications.router,
    users.router,
    prescriptions.router,
    discharge_summaries.router,
    medical_reports.router,
    documents.router,
    history.router,
    content.router,
    reminders.router,
    facilities.router,
):
    app.include_router(r, prefix=settings.API_PREFIX)

app.mount("/app", StaticFiles(directory="frontend", html=True), name="frontend")
app.include_router(ai_router.router, prefix=settings.API_PREFIX)
app.include_router(chats_router.router, prefix=settings.API_PREFIX)


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse(url="/app/", status_code=307)


@app.get("/health", tags=["System"])
def health():
    reachable = database_health()["status"] == "healthy"
    return JSONResponse({"status": "ok" if reachable else "degraded",
                         "database_configured": DATABASE_CONFIGURED,
                         "database_reachable": reachable},
                        status_code=200 if reachable else 503,
                        headers={"Cache-Control": "no-store"})
