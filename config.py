"""Central configuration module for CampusDock.

Reads secrets and runtime settings from environment variables (loaded from `.env`
via python-dotenv) so no passwords or cloud keys are ever hard-coded in source code.
"""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _to_bool(value: str | None, default: bool = False) -> bool:
    """Convert common string boolean values ('1', 'true', 'yes') into a Python bool."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    """Base Flask configuration used across all CampusDock environments."""

    # App & environment
    APP_NAME = "CampusDock"
    APP_TAGLINE = "Your Campus. Your Knowledge. One Dock."
    FLASK_ENV = os.getenv("FLASK_ENV", "development").strip().lower()
    DEBUG = _to_bool(os.getenv("FLASK_DEBUG"), default=(FLASK_ENV == "development"))

    # Security & sessions
    SECRET_KEY = os.getenv("SECRET_KEY", "")
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600  # 1 hour
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _to_bool(os.getenv("SESSION_COOKIE_SECURE"), default=False)

    # File upload limits & allowed academic formats
    MAX_CONTENT_LENGTH_MB = int(os.getenv("MAX_CONTENT_LENGTH_MB", "25"))
    MAX_CONTENT_LENGTH = MAX_CONTENT_LENGTH_MB * 1024 * 1024
    ALLOWED_EXTENSIONS = {"pdf", "ppt", "pptx", "docx"}

    # MySQL connection settings
    MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
    MYSQL_USER = os.getenv("MYSQL_USER", "root")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
    MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "campusdock")

    # Storage adapter settings ('local' for dev, 'azure' for Azure Blob Storage)
    STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local").strip().lower()
    _local_dir_raw = os.getenv("LOCAL_UPLOAD_DIR", "uploads")
    LOCAL_UPLOAD_DIR = str(
        Path(_local_dir_raw) if Path(_local_dir_raw).is_absolute() else BASE_DIR / _local_dir_raw
    )

    # Microsoft Azure Blob Storage settings (kept strictly server-side)
    AZURE_STORAGE_CONNECTION_STRING = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "").strip()
    AZURE_STORAGE_CONTAINER_NAME = os.getenv("AZURE_STORAGE_CONTAINER_NAME", "campusdock-notes").strip()
    AZURE_SAS_EXPIRY_MINUTES = int(os.getenv("AZURE_SAS_EXPIRY_MINUTES", "15"))

    # Seed defaults (used by seed.py only)
    SEED_ADMIN_NAME = os.getenv("SEED_ADMIN_NAME", "System Administrator").strip()
    SEED_ADMIN_EMAIL = os.getenv("SEED_ADMIN_EMAIL", "admin@campusdock.edu").strip().lower()
    SEED_ADMIN_PASSWORD = os.getenv("SEED_ADMIN_PASSWORD", "ChangeMe@2026")

    @classmethod
    def validate(cls) -> None:
        """Fail fast on invalid or unsafe configuration."""
        if not cls.SECRET_KEY:
            if cls.FLASK_ENV == "production":
                raise RuntimeError("SECRET_KEY must be set in production environment.")
            raise RuntimeError(
                "SECRET_KEY is missing. Copy `.env.example` to `.env` and set a random SECRET_KEY."
            )
        if cls.STORAGE_BACKEND not in {"local", "azure"}:
            raise ValueError(
                f"Invalid STORAGE_BACKEND '{cls.STORAGE_BACKEND}'. Expected 'local' or 'azure'."
            )

    @classmethod
    def is_azure_configured(cls) -> bool:
        """True only when Azure mode is selected AND required credentials are present."""
        return (
            cls.STORAGE_BACKEND == "azure"
            and bool(cls.AZURE_STORAGE_CONNECTION_STRING)
            and bool(cls.AZURE_STORAGE_CONTAINER_NAME)
        )

    @classmethod
    def storage_status(cls) -> dict:
        """Honest storage status summary for UI badges and health checks."""
        if cls.STORAGE_BACKEND == "azure":
            if cls.is_azure_configured():
                return {
                    "backend": "azure",
                    "label": "Azure Blob Storage",
                    "configured": True,
                    "detail": f"Private container: {cls.AZURE_STORAGE_CONTAINER_NAME}",
                }
            return {
                "backend": "azure",
                "label": "Azure Blob Storage (Not Configured)",
                "configured": False,
                "detail": "Missing AZURE_STORAGE_CONNECTION_STRING or container name.",
            }
        return {
            "backend": "local",
            "label": "Local Dev Storage",
            "configured": True,
            "detail": "Development adapter active (files stored in local uploads/ folder, not Azure).",
        }
