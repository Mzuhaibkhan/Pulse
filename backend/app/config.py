"""
Pulse Control Engine — Centralized Configuration

Uses pydantic-settings to read from environment variables with sensible defaults.
All components import: `from app.config import settings`

Precedence (highest to lowest):
  1. Environment variables
  2. .env file
  3. Default values defined here

Security note (Phase 1 — Secrets Management):
  The database connection URLs have NO defaults. They must be provided via the
  environment or a .env file, and their password component is validated
  against a blocklist of well-known credentials.
"""

from pydantic import field_validator
from pydantic_settings import BaseSettings
from typing import List, Optional
from urllib.parse import urlparse


# Passwords that must never appear in a database connection URL. The former
# hardcoded default ("pulse_secret") is included so it cannot be reintroduced
# through an environment variable or a .env file.
INSECURE_DB_PASSWORDS = frozenset(
    {"pulse_secret", "postgres", "changeme", "password", ""}
)


class Settings(BaseSettings):
    """Application-wide configuration. All values can be overridden via env vars."""

    # ── Redis ──
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: Optional[str] = None
    # Optional Redis AUTH password. Declared in Phase 1 so the value can be
    # supplied via env var / .env; it is deliberately NOT wired into any Redis
    # client yet (that is Phase 2). None/empty = Redis runs unauthenticated.

    # ── Database ──
    # REQUIRED — no insecure defaults. Supply both via environment variables
    # or a .env file, for example:
    #   DATABASE_URL=postgresql+asyncpg://pulse:<strong-password>@localhost:5432/pulse_db
    #   DATABASE_URL_SYNC=postgresql://pulse:<strong-password>@localhost:5432/pulse_db
    # Settings() raises a ValidationError if either is absent. That is
    # intentional: fail fast rather than silently connect with a well-known
    # credential baked into the source tree.
    database_url: str
    database_url_sync: str

    # ── ML Model ──
    model_path: str = "app/ml/models/devops_rf_model.pkl"
    prediction_confidence_threshold: float = 0.7
    # Predictions below this confidence are logged but not acted upon.
    # Range: 0.0–1.0. At 0.7, the model must be ≥70% confident
    # before triggering autonomous remediation.

    # ── Control Loop ──
    cooldown_ttl_seconds: int = 300
    # Seconds after a remediation before the same (pipeline, container)
    # pair can be acted on again. Prevents catastrophic restart loops.

    # ── Server ──
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "info"
    cors_origins: List[str] = ["http://localhost:3000"]

    # ── Feature Engineering ──
    poll_interval_sec: int = 3
    feature_warmup_samples: int = 12
    # Samples required before computing rolling-window features.
    # 12 samples × 3 seconds = 36-second warm-up period.

    # ── Batch Insert ──
    batch_insert_size: int = 10
    # Accumulate up to this many raw_metrics rows before flushing to DB.
    batch_insert_flush_interval_sec: float = 1.0
    # Max seconds to hold buffered rows even if batch_insert_size not reached.

    # ── Data Retention ──
    data_retention_days: int = 30
    # TimescaleDB chunks older than this are automatically dropped.
    # Set to 0 to disable retention policy.

    # ── Validators ──
    @field_validator("database_url", "database_url_sync")
    @classmethod
    def _reject_insecure_db_password(cls, value: str) -> str:
        """Refuse connection URLs carrying a well-known or empty password.

        Parses the password component out of the URL and rejects it when it is
        empty or listed in INSECURE_DB_PASSWORDS. This prevents the former
        hardcoded credential (or any other default) from being reintroduced
        through an environment variable or .env file.
        """
        password = urlparse(value).password or ""
        if password.lower() in INSECURE_DB_PASSWORDS:
            raise ValueError(
                "Insecure database password detected in connection URL. "
                "Set a strong POSTGRES_PASSWORD and rebuild "
                "DATABASE_URL / DATABASE_URL_SYNC. Rejected passwords: "
                f"{sorted(p for p in INSECURE_DB_PASSWORDS if p)} "
                "(and empty)."
            )
        return value

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
