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

Security note (Phase 2 — Redis Hardening):
  Redis requires AUTH in the Docker stack. The password is read from
  REDIS_PASSWORD_FILE (a Docker secret) or, for local development, from
  REDIS_PASSWORD. Every Redis client passes `settings.redis_password`.

Security note (Phase 3 — Postgres Hardening):
  In the Docker stack DATABASE_URL authenticates as the least-privilege
  `pulse_app` role (SELECT/INSERT on telemetry + audit tables, UPDATE on the
  pipeline registry), not as the `pulse` superuser.

Security note (Phase 4 — Docker Socket Exposure):
  The backend no longer mounts /var/run/docker.sock. DOCKER_HOST points the
  remediation executor at a socket proxy that only allows stop/restart/kill.
"""

from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings
from typing import List, Optional
from urllib.parse import urlparse


# Passwords that must never appear in a database connection URL. The former
# hardcoded default ("pulse_secret") is included so it cannot be reintroduced
# through an environment variable or a .env file.
INSECURE_DB_PASSWORDS = frozenset(
    {"pulse_secret", "postgres", "changeme", "password", ""}
)

# Template placeholder used across the *.env.example files. Sending it as a
# real AUTH password would only ever produce a confusing WRONGPASS error.
PLACEHOLDER_SECRET = "__SET_ME__"

# Reported by /api/health and OpenAPI metadata.
APP_VERSION = "2.1.0"


class Settings(BaseSettings):
    """Application-wide configuration. All values can be overridden via env vars."""

    # ── Redis ──
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: Optional[str] = None
    # Redis AUTH password. None/empty = connect without AUTH (local Redis only;
    # the Docker stack always requires a password).
    redis_password_file: Optional[str] = None
    # Path to a file holding the Redis password (e.g. the Docker secret
    # /run/secrets/redis_password). Takes precedence over redis_password.
    # Trailing newlines are stripped, matching `$(cat ...)` on the server side.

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
    telemetry_staleness_seconds: int = 60
    # Remediation is skipped for payloads older than this. Redis Streams
    # redeliver unacknowledged messages, so a replayed burst must never
    # restart a container for a crash that is already in the past.
    docker_host: Optional[str] = None
    # Docker Engine endpoint for pipelines on THIS host (registry host
    # localhost/127.0.0.1), e.g. tcp://docker-socket-proxy:2375 in the Docker
    # stack. Takes precedence over the pipeline's socket_path. Read from the
    # standard DOCKER_HOST variable, which the docker CLI also honours.

    # ── Server ──
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "info"
    log_format: str = "json"
    # "json" renders structured JSON via orjson; "console" renders colored
    # human-readable output for local development.
    cors_origins: List[str] = ["http://localhost:3000"]
    max_websocket_connections: int = 50
    # Cap concurrent dashboard WebSocket clients; extra handshakes close
    # with 1013 (Try Again Later) so slow fan-outs cannot exhaust memory.

    # ── Feature Engineering ──
    poll_interval_sec: int = 3
    feature_warmup_samples: int = 12
    # Samples required before computing rolling-window features.
    # 12 samples × 3 seconds = 36-second warm-up period.

    # ── Ingestion ──
    processing_queue_size: int = 1000
    # Max metrics waiting per processing shard. A full shard stops the
    # subscriber reading until space frees (backpressure); Redis Streams
    # buffer the rest.
    processing_workers: int = 4
    # Number of processing shards. Each (pipeline, container) is pinned to
    # one shard, so a container's metrics are still handled in order.
    telemetry_bootstrap_streams: List[str] = ["dev-local", "prod-payments"]
    # Streams whose consumer group is created on connect, before the first
    # agent message arrives. Pipeline ids, without the pulse:telemetry: prefix.
    stream_scan_interval_sec: int = 30
    # How often the subscriber scans Redis for streams from new pipelines.
    auto_register_pipelines: bool = True
    # Register a pipeline in the registry on its first metric or stream.
    # Disable to require POST /api/pipelines before any remediation.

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

    @model_validator(mode="after")
    def _resolve_redis_password(self) -> "Settings":
        """Load the Redis password from redis_password_file when configured.

        Normalises an empty password to None and rejects the template
        placeholder so a copied-but-unedited .env fails fast at startup.
        """
        if self.redis_password_file:
            try:
                secret = Path(self.redis_password_file).read_text(encoding="utf-8")
            except OSError as exc:
                raise ValueError(
                    f"Cannot read REDIS_PASSWORD_FILE "
                    f"({self.redis_password_file}): {exc.strerror}"
                ) from exc
            self.redis_password = secret.rstrip("\n")

        if not self.redis_password:
            self.redis_password = None
        elif self.redis_password == PLACEHOLDER_SECRET:
            raise ValueError(
                f"Redis password is still the {PLACEHOLDER_SECRET} placeholder. "
                "Set REDIS_PASSWORD / REDIS_PASSWORD_FILE to the real value, "
                "or leave it empty for an unauthenticated local Redis."
            )
        return self

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
