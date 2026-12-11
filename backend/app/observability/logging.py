"""
Pulse Control Engine — Structured JSON Logging (Phase 3.2)

Replaces plain `logging.getLogger()` string formatting with structured
JSON logs using the `structlog` library.

Each log entry is a machine-parseable JSON object:
{
  "timestamp":       "2026-09-29T00:05:27Z",
  "level":           "INFO",
  "logger":          "pulse.control.loop",
  "event":           "IMPENDING_CRASH detected — triggering remediation",
  "pipeline_id":     "prod-payments",
  "container_id":    "a1b2c3d4",
  "container_name":  "payments-api",
  "confidence":      0.94,
  "processing_ms":   2.3,
  "correlation_id":  "7f3a9b2c"
}

Benefits over plain text logging:
  - Machine-parseable: directly ingestible by ELK, Loki, CloudWatch, Datadog
  - Correlation IDs: trace a single metric through all 6 control loop stages
  - Structured fields: filter by pipeline_id, container_id, level in log queries
  - orjson serialiser: 5–10× faster JSON rendering than stdlib json

Setup:
  Call configure_logging() ONCE during FastAPI lifespan startup (in main.py).
  Then use get_logger(__name__) in each module as a drop-in for getLogger().

  structlog automatically adds:
    - timestamp (ISO 8601 UTC)
    - log_level
    - logger (from __name__)
    - All keyword args passed to log calls as top-level JSON fields

Usage:
    from app.observability.logging import get_logger, bind_ctx

    log = get_logger(__name__)

    # Simple message
    log.info("metric ingested", pipeline_id="prod", container_id="abc123")

    # With timing
    log.info("batch flush complete", rows=10, duration_ms=2.4)

    # Bind context for all subsequent calls in a request/task
    ctx_log = bind_ctx(log, correlation_id="req-7f3a9b2c", pipeline_id="prod")
    ctx_log.warning("low confidence", confidence=0.52)
"""

import logging
import sys
import uuid
from typing import Any, MutableMapping

import structlog
from structlog.types import Processor
import orjson


# ── orjson-based renderer ──────────────────────────────────────────────────────

def _orjson_renderer(logger: Any, method_name: str, event_dict: MutableMapping[str, Any]) -> str:  # noqa: ARG001
    """Render structlog event dict to a JSON string using orjson.

    orjson is 5–10× faster than stdlib json and handles datetime/UUID natively.
    Returns a UTF-8 string (structlog passes this to the underlying handler).
    """
    return orjson.dumps(event_dict, default=str).decode("utf-8")


# ── Configuration ──────────────────────────────────────────────────────────────

_configured = False


def configure_logging(
    log_level: str = "INFO",
    json_logs: bool | None = None,
) -> None:
    """Configure structured JSON logging for the entire application.

    Call ONCE during FastAPI lifespan startup. Subsequent calls are no-ops.
    Must be called before any module calls get_logger() or logging.getLogger().

    Args:
        log_level:  Minimum log level: DEBUG | INFO | WARNING | ERROR | CRITICAL
        json_logs:  True = JSON output (production/docker), False = pretty dev output.
                    When None, reads settings.log_format ("json" vs "console").
    """
    global _configured
    if _configured:
        return

    if json_logs is None:
        from app.config import settings

        json_logs = settings.log_format.lower() != "console"

    level = getattr(logging, log_level.upper(), logging.INFO)

    shared_processors: list[Processor] = [
        # Adds log_level field
        structlog.stdlib.add_log_level,
        # Adds logger field from bound logger name / stdlib LogRecord name
        structlog.stdlib.add_logger_name,
        # Adds timestamp in ISO 8601 UTC format
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        # Merges any extra context bound via bind_ctx() or bind_contextvars()
        structlog.contextvars.merge_contextvars,
        # Formats exceptions into the JSON payload
        structlog.processors.format_exc_info,
    ]

    renderer: Processor = (
        _orjson_renderer
        if json_logs
        else structlog.dev.ConsoleRenderer(colors=True)
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    # Force-replace any pre-installed root handlers (e.g. uvicorn defaults) so
    # both stdlib logging.getLogger() and structlog flow through ProcessorFormatter.
    logging.basicConfig(
        level=level,
        handlers=[handler],
        force=True,
    )

    # Silence noisy third-party loggers
    for noisy in ("uvicorn.access", "sqlalchemy.engine", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    structlog.configure(
        processors=shared_processors
        + [structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
    _configured = True


# ── Public API ─────────────────────────────────────────────────────────────────

def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Get a structlog bound logger for a module.

    Drop-in replacement for logging.getLogger(name).

    Usage:
        log = get_logger(__name__)
        log.info("event", key="value")

    Args:
        name: Typically __name__ of the calling module.
    """
    return structlog.get_logger(name)


def bind_ctx(
    logger: structlog.stdlib.BoundLogger,
    **context: Any,
) -> structlog.stdlib.BoundLogger:
    """Bind extra context fields to a logger for all subsequent calls.

    Creates a new bound logger — the original logger is unchanged.
    Useful for adding correlation_id, pipeline_id, container_id to
    all log calls within a request or control-loop iteration.

    Usage:
        log = get_logger(__name__)
        ctx = bind_ctx(log, correlation_id=new_correlation_id(), pipeline_id="prod")
        ctx.info("processing metric")  # → includes pipeline_id + correlation_id
        ctx.warning("high CPU")        # → same context auto-included

    Args:
        logger:   Existing structlog bound logger.
        **context: Key/value fields to bind.

    Returns:
        New bound logger with context merged in.
    """
    return logger.bind(**context)


def new_correlation_id() -> str:
    """Generate a short random correlation ID for request tracing.

    Format: first 8 chars of a UUID4 hex string.
    Example: "7f3a9b2c"

    Short enough to not bloat log lines, unique enough for correlation
    within a single pipeline's 3-second processing window.
    """
    return uuid.uuid4().hex[:8]
