from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .config import settings
from .constants import Role
from .database import Base, SessionLocal, engine
from .models import PatientProfile, User  # noqa: F401  (imports register all models)
from .routers import (
    auth,
    content,
    discharge_summaries,
    documents,
    history,
    medical_reports,
    prescriptions,
    users,
)
from .routers import ai as ai_router
from .security import hash_password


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
    Base.metadata.create_all(bind=engine)
    Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
    _seed_admin()
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Milestone 1 - Patient & Healthcare Information Management System",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten for production
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (
    auth.router,
    users.router,
    prescriptions.router,
    discharge_summaries.router,
    medical_reports.router,
    documents.router,
    history.router,
    content.router,
):
    app.include_router(r, prefix=settings.API_PREFIX)
    
app.mount("/app", StaticFiles(directory="frontend", html=True), name="frontend")

app.include_router(ai_router.router, prefix=settings.API_PREFIX)


@app.get("/health", tags=["System"])
def health():
    return {"status": "ok"}
