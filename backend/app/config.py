"""
Pulse Control Engine — Centralized Configuration

Uses pydantic-settings to read from environment variables with sensible defaults.
All components import: `from app.config import settings`

Precedence (highest to lowest):
  1. Environment variables
  2. .env file
  3. Default values defined here
"""

from pydantic_settings import BaseSettings
from typing import List


class Settings(BaseSettings):
    """Application-wide configuration. All values can be overridden via env vars."""

    # ── Redis ──
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0

    # ── Database ──
    database_url: str = (
        "postgresql+asyncpg://pulse:pulse_secret@localhost:5432/pulse_db"
    )
    database_url_sync: str = (
        "postgresql://pulse:pulse_secret@localhost:5432/pulse_db"
    )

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

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
