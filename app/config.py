from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    PROJECT_NAME: str = "AI-Driven Healthcare Assistance Platform"
    API_PREFIX: str = "/api/v1"

    DATABASE_URL: str = "postgresql+psycopg2://postgres:postgres@localhost:5432/healthcare"

    SECRET_KEY: str = "change-me-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480

    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_MB: int = 4

    # Milestone 2: AI features. "auto" uses the AI when OPENAI_API_KEY is set, otherwise the offline demo mode.
    AI_PROVIDER: str = "auto"
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    # Optional local Indic-Speak service; leave empty to use browser speech fallback.
    INDIC_SPEAK_URL: Optional[str] = "http://127.0.0.1:8765/synthesize"

    # Browser-visible API key restricted to Maps Embed API and the application website.
    GOOGLE_MAPS_EMBED_API_KEY: Optional[str] = None

    # Optional caregiver SMS delivery (Twilio); reminders still work without these settings.
    TWILIO_ACCOUNT_SID: Optional[str] = None
    TWILIO_AUTH_TOKEN: Optional[str] = None
    TWILIO_FROM_NUMBER: Optional[str] = None

    # Scheduled medication dispatch and Web Push (configure deployment secrets to enable).
    REMINDER_CRON_SECRET: Optional[str] = None
    VAPID_PUBLIC_KEY: Optional[str] = None
    VAPID_PRIVATE_KEY: Optional[str] = None
    VAPID_SUBJECT: str = "mailto:admin@example.com"

    FIRST_ADMIN_PHONE: Optional[str] = None
    FIRST_ADMIN_EMAIL: Optional[str] = None
    FIRST_ADMIN_PASSWORD: Optional[str] = None
    FIRST_ADMIN_NAME: str = "System Admin"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
