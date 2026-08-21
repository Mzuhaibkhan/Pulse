# Layer 2 — The Control Engine: 5-Phase Implementation Blueprint

> **Scope:** Complete step-by-step implementation guide for the FastAPI backend, Redis subscriber, Feature Engineering, ML Inference, Pipeline Registry, Cooldown Store, Action Executor, Audit Logger, WebSocket Gateway, TimescaleDB/PostgreSQL storage, and REST API
> **Target Directory:** `c:\Github\Pulse\Pulse\backend\`, `c:\Github\Pulse\Pulse\infrastructure\`
> **Architecture Reference:** [ARCHITECTURE.md](file:///c:/Github/Pulse/Pulse/docs/ARCHITECTURE.md)
> **Improved Plan Reference:** [implementation_plan_layer2.md](file:///c:/Github/Pulse/Pulse/docs/implementation_plan_layer2.md)
> **Total Estimated Files:** 29 (28 new + 1 modified)
> **Total Estimated Lines of Code:** ~4,500

---

## How to Read This Document

This document breaks the entire Layer 2 implementation into **5 sequential phases**. Each phase is self-contained, produces a **testable deliverable**, and must be verified before proceeding to the next. Within each phase, every file is specified with:

- **Complete class/function signatures** with every parameter, return type, and docstring
- **Line-by-line implementation logic** — pseudocode-level detail for every non-trivial function
- **Data flow diagrams** — how data moves between components within each phase
- **Edge cases and error handling** — every `try/except`, every validation, every boundary condition
- **SQL schemas** — every column, index, constraint, and the reasoning behind each
- **Testing commands** — exact shell commands to verify the phase works

```mermaid
graph LR
    P1["Phase 1\nProject Foundation\n& Database"]
    P2["Phase 2\nStorage\nLayer"]
    P3["Phase 3\nIngestion\nPipeline"]
    P4["Phase 4\nIntelligence\n& Control"]
    P5["Phase 5\nReal-Time Gateway\n& Application"]

    P1 --> P2 --> P3 --> P4 --> P5

    style P1 fill:#16213e,stroke:#a6e3a1,color:#cdd6f4
    style P2 fill:#16213e,stroke:#89b4fa,color:#cdd6f4
    style P3 fill:#16213e,stroke:#f9e2af,color:#cdd6f4
    style P4 fill:#16213e,stroke:#cba6f7,color:#cdd6f4
    style P5 fill:#16213e,stroke:#e94560,color:#cdd6f4
```

---

# Phase 1: Project Foundation & Database Infrastructure

**Objective:** Set up the entire Python project scaffold, install all dependencies, configure the application, define all data models, provision TimescaleDB, and create the database schema. After this phase, you will have a running database with verified tables and a fully structured Python project ready for implementation.

**Deliverables:**
- `backend/requirements.txt` — All pinned dependencies
- `backend/.env.example` — Environment variable template
- `backend/.dockerignore` — Docker build exclusions
- `backend/app/__init__.py` and all sub-package `__init__.py` files
- `backend/app/config.py` — Centralized Pydantic Settings
- `backend/app/api/schemas.py` — All Pydantic models
- `infrastructure/docker-compose.yml` — [MODIFY] Add TimescaleDB + backend services
- `infrastructure/config/init.sql` — Database DDL

**Estimated time:** 3-4 hours

---

## 1.1 — Python Dependencies

**File:** [requirements.txt](file:///c:/Github/Pulse/Pulse/backend/requirements.txt)

```
# ══════════════════════════════════════════════════════════════════
# Pulse Control Engine — Python Dependencies
# All versions pinned for reproducibility
# ══════════════════════════════════════════════════════════════════

# Core Framework
fastapi==0.115.0
uvicorn[standard]==0.30.6
pydantic==2.9.0
pydantic-settings==2.5.0

# Redis
redis[hiredis]==5.1.0

# Database
sqlalchemy[asyncio]==2.0.32
asyncpg==0.29.0
psycopg2-binary==2.9.9

# Data Science / ML
pandas==2.2.2
numpy==1.26.4
scikit-learn==1.5.1
joblib==1.4.2

# WebSocket
websockets==12.0

# Utilities
python-dotenv==1.0.1
orjson==3.10.7
```

**Why each dependency:**

| Package | Purpose | Why This Version |
|---|---|---|
| `fastapi==0.115.0` | Async web framework — REST API + WebSocket server | Latest stable with lifespan support |
| `uvicorn[standard]==0.30.6` | ASGI server with lifespan, HTTP/2, WebSocket support | `[standard]` includes `httptools` + `uvloop` for performance |
| `pydantic==2.9.0` | Data validation for metric payloads | v2 is 5-50x faster than v1 due to Rust core |
| `pydantic-settings==2.5.0` | Environment-variable-based configuration | Reads `.env` files + env vars automatically |
| `redis[hiredis]==5.1.0` | Async Redis client with C-extension parser | `[hiredis]` provides 10x faster parsing for Pub/Sub |
| `sqlalchemy[asyncio]==2.0.32` | Async ORM for PostgreSQL/TimescaleDB | `[asyncio]` enables `create_async_engine` |
| `asyncpg==0.29.0` | Native async PostgreSQL driver | Fastest Python PostgreSQL driver (~3x faster than psycopg2) |
| `psycopg2-binary==2.9.9` | Synchronous PostgreSQL driver | Used only for DDL setup scripts (not runtime) |
| `pandas==2.2.2` | Rolling-window feature engineering | Industry standard for tabular time-series |
| `numpy==1.26.4` | Numeric operations for ML feature arrays | Required by pandas + scikit-learn |
| `scikit-learn==1.5.1` | ML model loading and inference | `predict_proba()` for confidence-scored predictions |
| `joblib==1.4.2` | Model serialization/deserialization | Standard for sklearn `.pkl` models |
| `websockets==12.0` | WebSocket protocol support | Used by FastAPI's WebSocket implementation |
| `python-dotenv==1.0.1` | Load `.env` files during development | Automatically reads `.env` on startup |
| `orjson==3.10.7` | High-performance JSON serialization | 3-10x faster than stdlib `json`; critical for WebSocket throughput |

---

## 1.2 — Environment Configuration Template

**File:** [.env.example](file:///c:/Github/Pulse/Pulse/backend/.env.example)

```env
# ══════════════════════════════════════════════════════════════════
# Pulse Control Engine — Environment Variables
# Copy to .env and modify for your environment
# ══════════════════════════════════════════════════════════════════

# ── Redis ──
REDIS_HOST=localhost
REDIS_PORT=6379
REDIS_DB=0

# ── PostgreSQL / TimescaleDB ──
DATABASE_URL=postgresql+asyncpg://pulse:pulse_secret@localhost:5432/pulse_db
DATABASE_URL_SYNC=postgresql://pulse:pulse_secret@localhost:5432/pulse_db

# ── ML Model ──
MODEL_PATH=app/ml/models/devops_rf_model.pkl
PREDICTION_CONFIDENCE_THRESHOLD=0.7

# ── Control Loop ──
COOLDOWN_TTL_SECONDS=300

# ── Server ──
HOST=0.0.0.0
PORT=8000
LOG_LEVEL=info
CORS_ORIGINS=["http://localhost:3000"]

# ── Feature Engineering ──
POLL_INTERVAL_SEC=3
FEATURE_WARMUP_SAMPLES=12

# ── Batch Insert (NEW) ──
BATCH_INSERT_SIZE=10
BATCH_INSERT_FLUSH_INTERVAL_SEC=1.0

# ── Data Retention (NEW) ──
DATA_RETENTION_DAYS=30
```

---

## 1.3 — Docker Build Exclusions

**File:** [.dockerignore](file:///c:/Github/Pulse/Pulse/backend/.dockerignore)

```
__pycache__
*.pyc
.env
.venv
.git
*.md
tests/
.pytest_cache/
.mypy_cache/
```

---

## 1.4 — Directory Skeleton

Create the complete directory tree with empty `__init__.py` files:

```
backend/
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── config.py
│   ├── ingestion/
│   │   ├── __init__.py
│   │   ├── subscriber.py
│   │   └── feature_engine.py
│   ├── ml/
│   │   ├── __init__.py
│   │   ├── classifier.py
│   │   └── models/
│   │       └── .gitkeep
│   ├── control/
│   │   ├── __init__.py
│   │   ├── loop.py
│   │   ├── registry.py
│   │   ├── cooldown.py
│   │   └── executor.py
│   ├── gateway/
│   │   ├── __init__.py
│   │   └── websocket.py
│   ├── storage/
│   │   ├── __init__.py
│   │   ├── database.py
│   │   ├── timescale.py
│   │   └── audit.py
│   └── api/
│       ├── __init__.py
│       ├── routes.py
│       └── schemas.py
├── scripts/
│   ├── init_db.py
│   └── create_dummy_model.py
├── requirements.txt
├── Dockerfile
├── .env.example
└── .dockerignore
```

Every `__init__.py` will be empty initially — they exist solely to make Python treat directories as packages.

---

## 1.5 — Centralized Configuration

**File:** [config.py](file:///c:/Github/Pulse/Pulse/backend/app/config.py)

```python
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
    # Range: 0.0 to 1.0. At 0.7, the model must be 70% confident
    # before triggering autonomous remediation.

    # ── Control Loop ──
    cooldown_ttl_seconds: int = 300
    # Time in seconds after a remediation action before the same
    # (pipeline_id, container_id) pair can be acted upon again.
    # Prevents catastrophic scaling loops.

    # ── Server ──
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "info"
    cors_origins: List[str] = ["http://localhost:3000"]

    # ── Feature Engineering ──
    poll_interval_sec: int = 3
    feature_warmup_samples: int = 12
    # Number of samples required before computing features.
    # At 3-second intervals: 12 samples = 36 seconds warm-up.

    # ── Batch Insert (NEW in v2) ──
    batch_insert_size: int = 10
    # Accumulate up to this many raw_metrics rows before flushing to DB.
    batch_insert_flush_interval_sec: float = 1.0
    # Maximum time (seconds) to hold buffered rows before flushing,
    # even if batch_insert_size hasn't been reached.

    # ── Data Retention (NEW in v2) ──
    data_retention_days: int = 30
    # TimescaleDB chunks older than this are automatically dropped.
    # Set to 0 to disable retention policy.

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
```

**Key design decisions:**
- **`prediction_confidence_threshold = 0.7`**: The ML model outputs probabilities per class. We only act on predictions where the model is ≥70% confident. This prevents costly false-positive remediations.
- **`batch_insert_size = 10`**: At 3-second intervals with 5 containers, that's ~5 inserts every 3 seconds. Batching to 10 means one DB round-trip every ~6 seconds instead of 5 per 3 seconds.
- **`feature_warmup_samples = 12`**: Rolling windows need historical data. 12 samples × 3 seconds = 36 seconds of data collection before the first prediction. This is acceptable — containers don't crash in 36 seconds from a cold start.

---

## 1.6 — Pydantic Data Models

**File:** [schemas.py](file:///c:/Github/Pulse/Pulse/backend/app/api/schemas.py)

```python
"""
Pulse Control Engine — Pydantic Data Models

All data transfer objects for:
- Metric ingestion (from C++ agents via Redis)
- Feature vectors (output of feature engineering)
- ML predictions (output of classifier)
- Action events (remediation audit trail)
- Pipeline registry (execution context management)
- WebSocket messages (real-time push to dashboards)
- REST API request/response schemas
"""

from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime
from enum import IntEnum, Enum


# ═══════════════════════════════════════════════════════════════════
# Enums
# ═══════════════════════════════════════════════════════════════════

class PredictionState(IntEnum):
    """ML classifier output states.

    These map directly to the Random Forest's class labels:
      0 = Normal operating range
      1 = High load detected, but pattern indicates natural recovery
      2 = Sustained exhaustion — failure predicted within 3 minutes
    """
    HEALTHY = 0
    TRANSIENT_SPIKE = 1
    IMPENDING_CRASH = 2


class ActionType(str, Enum):
    """Types of remediation actions the system can execute."""
    RESTART = "restart"
    SCALE_UP = "scale_up"
    SCALE_DOWN = "scale_down"


class ActionResult(str, Enum):
    """Outcome of a remediation action."""
    SUCCESS = "success"         # Docker command succeeded
    FAILED = "failed"           # Docker command failed (non-zero exit, timeout)
    SUPPRESSED = "suppressed"   # Action blocked by cooldown


# ═══════════════════════════════════════════════════════════════════
# Metric Payload (from C++ Agent via Redis)
# ═══════════════════════════════════════════════════════════════════

class MetricData(BaseModel):
    """Inner metrics object matching the C++ agent's JSON schema.

    Supports both v1 (original) and v2 (enriched) payloads.
    v2 fields are Optional with defaults for backward compatibility.
    """
    cpu_usage_pct: float                    # 0.0 - N*100.0
    memory_usage_mb: float                  # Current RSS in MB
    memory_limit_mb: float                  # Container memory limit in MB
    memory_usage_pct: float = 0.0           # (v2) Pre-computed usage/limit %
    disk_read_bytes: int                    # Cumulative bytes read
    disk_write_bytes: int                   # Cumulative bytes written
    network_rx_bytes: int                   # Cumulative bytes received
    network_tx_bytes: int                   # Cumulative bytes transmitted
    tcp_connections: int                    # Currently open TCP connections
    packet_drops: int                       # rx_dropped + tx_dropped
    pids_current: int = 0                   # (v2) Running process count


class MetricPayload(BaseModel):
    """Complete metric payload as published by the C++ agent.

    Supports both v1 and v2 agent payloads through Optional fields.

    v1 fields (always present):
      pipeline_id, container_id, container_name, timestamp, metrics

    v2 fields (present from improved agents):
      agent_version, host_hostname, collection_duration_ms
    """
    pipeline_id: str
    container_id: str
    container_name: str
    timestamp: datetime
    metrics: MetricData

    # v2 enrichment fields (backward compatible)
    agent_version: str = "unknown"
    host_hostname: str = "unknown"
    collection_duration_ms: int = 0


# ═══════════════════════════════════════════════════════════════════
# Feature Vector (output of Feature Engineering)
# ═══════════════════════════════════════════════════════════════════

class FeatureVector(BaseModel):
    """Engineered features fed to the ML model.

    The 5 core features:
      1. cpu_1m_avg     — Rolling mean of CPU over 1 minute (smooths noise)
      2. cpu_5m_avg     — Rolling mean of CPU over 5 minutes (sustained trends)
      3. mem_30s_delta  — Memory change over 30 seconds (leak detection)
      4. net_rx_1m_std  — Network RX volatility over 1 minute (spike detection)
      5. cpu_mem_ratio  — Instantaneous CPU/memory imbalance

    Plus pass-through fields for dashboard display.
    """
    pipeline_id: str
    container_id: str
    container_name: str
    timestamp: datetime

    # Core ML features
    cpu_1m_avg: float
    cpu_5m_avg: float
    mem_30s_delta: float
    net_rx_1m_std: float
    cpu_mem_ratio: float

    # Pass-through for dashboard
    raw_cpu: float
    raw_memory_mb: float
    raw_memory_pct: float = 0.0       # (v2) Memory usage percentage
    raw_pids: int = 0                 # (v2) Process count


# ═══════════════════════════════════════════════════════════════════
# Prediction Result
# ═══════════════════════════════════════════════════════════════════

class PredictionResult(BaseModel):
    """Output of the ML classifier for a single container evaluation.

    Contains the predicted state (0/1/2), the model's confidence in that
    prediction, and the full feature vector that produced it — critical
    for audit compliance and debugging false positives.
    """
    pipeline_id: str
    container_id: str
    container_name: str
    timestamp: datetime
    state: PredictionState                  # 0, 1, or 2
    confidence: float = Field(ge=0.0, le=1.0)
    features: FeatureVector
    state_label: str                        # "HEALTHY", "TRANSIENT_SPIKE", "IMPENDING_CRASH"


# ═══════════════════════════════════════════════════════════════════
# Action Event (for audit log + WebSocket push)
# ═══════════════════════════════════════════════════════════════════

class ActionEvent(BaseModel):
    """Record of an autonomous remediation action.

    Every action — successful, failed, or suppressed — is recorded
    with full context. This is the source of truth for compliance audits.
    """
    pipeline_id: str
    container_id: str
    container_name: str
    timestamp: datetime
    action_type: ActionType
    confidence: float
    prediction_state: PredictionState
    features_snapshot: Dict[str, Any]       # Full feature vector at decision time
    result: ActionResult
    error_message: Optional[str] = None
    cooldown_set: bool = True
    cooldown_ttl_sec: int = 300


# ═══════════════════════════════════════════════════════════════════
# Pipeline Registry
# ═══════════════════════════════════════════════════════════════════

class PipelineConfig(BaseModel):
    """Execution context for a monitored pipeline.

    Contains everything needed to route remediation commands
    to the correct Docker host.
    """
    pipeline_id: str
    display_name: str
    environment: str = "production"         # production, staging, development
    host: str
    port: int = 2375
    socket_path: str = "/var/run/docker.sock"
    docker_context: Optional[str] = None
    credentials: Optional[Dict[str, str]] = None
    is_active: bool = True
    cooldown_ttl_override: Optional[int] = None  # (v2) Per-pipeline cooldown TTL


class PipelineCreateRequest(BaseModel):
    """Request body for POST /api/pipelines"""
    pipeline_id: str
    display_name: str
    environment: str = "production"
    host: str
    port: int = 2375
    socket_path: str = "/var/run/docker.sock"
    docker_context: Optional[str] = None
    cooldown_ttl_override: Optional[int] = None


class PipelineListResponse(BaseModel):
    """Response for GET /api/pipelines"""
    pipelines: List[PipelineConfig]
    total: int


# ═══════════════════════════════════════════════════════════════════
# WebSocket Messages
# ═══════════════════════════════════════════════════════════════════

class WSMessage(BaseModel):
    """Envelope for all WebSocket pushes.

    All three message types follow this structure:
      { "type": "metric|prediction|action", "data": {...}, "timestamp": "..." }
    """
    type: str                               # "metric", "prediction", "action"
    data: Dict[str, Any]
    timestamp: datetime


# ═══════════════════════════════════════════════════════════════════
# REST API — Pagination & Fleet Status
# ═══════════════════════════════════════════════════════════════════

class PaginatedResponse(BaseModel):
    """Generic paginated response wrapper."""
    items: List[Dict[str, Any]]
    total: int
    limit: int
    offset: int


class FleetStatus(BaseModel):
    """Fleet-wide status summary for the dashboard."""
    total_pipelines: int
    active_pipelines: int
    total_containers_tracked: int
    active_cooldowns: int
    predictions_last_minute: Dict[str, int]  # {"HEALTHY": N, "TRANSIENT": N, "CRASH": N}
    websocket_connections: int


class ComponentHealth(BaseModel):
    """Health status of a single system component."""
    name: str
    status: str                             # "healthy", "degraded", "unavailable"
    message: str = ""
    latency_ms: Optional[float] = None


class SystemHealth(BaseModel):
    """Full system health report."""
    status: str                             # "healthy", "degraded", "unavailable"
    version: str
    uptime_seconds: float
    components: List[ComponentHealth]
```

---

## 1.7 — Docker Compose Additions

**File:** [docker-compose.yml](file:///c:/Github/Pulse/Pulse/infrastructure/docker-compose.yml) — **[MODIFY]**

Add the following services to the existing Layer 1 docker-compose file:

```yaml
  # ── TimescaleDB (PostgreSQL + Time-Series Extension) ──
  timescaledb:
    image: timescale/timescaledb:latest-pg16
    container_name: pulse-timescaledb
    environment:
      POSTGRES_USER: pulse
      POSTGRES_PASSWORD: pulse_secret
      POSTGRES_DB: pulse_db
    ports:
      - "5432:5432"
    volumes:
      - timescaledb_data:/var/lib/postgresql/data
      - ./config/init.sql:/docker-entrypoint-initdb.d/init.sql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U pulse -d pulse_db"]
      interval: 5s
      timeout: 5s
      retries: 10
      start_period: 15s                     # TimescaleDB takes longer to initialize
    labels:
      com.pulse.role: infrastructure
      com.pulse.component: database
    restart: unless-stopped
    networks:
      - pulse-net

  # ── Pulse Backend (FastAPI Control Engine) ──
  pulse-backend:
    build:
      context: ../backend
      dockerfile: Dockerfile
    container_name: pulse-backend
    environment:
      - REDIS_HOST=redis
      - REDIS_PORT=6379
      - DATABASE_URL=postgresql+asyncpg://pulse:pulse_secret@timescaledb:5432/pulse_db
      - DATABASE_URL_SYNC=postgresql://pulse:pulse_secret@timescaledb:5432/pulse_db
      - MODEL_PATH=app/ml/models/devops_rf_model.pkl
      - COOLDOWN_TTL_SECONDS=300
      - PREDICTION_CONFIDENCE_THRESHOLD=0.7
      - HOST=0.0.0.0
      - PORT=8000
      - LOG_LEVEL=info
      - CORS_ORIGINS=["http://localhost:3000"]
      - BATCH_INSERT_SIZE=10
      - BATCH_INSERT_FLUSH_INTERVAL_SEC=1.0
      - DATA_RETENTION_DAYS=30
    ports:
      - "8000:8000"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock   # For remediation commands
    depends_on:
      redis:
        condition: service_healthy
      timescaledb:
        condition: service_healthy
    labels:
      com.pulse.role: infrastructure
      com.pulse.component: control-engine
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/api/health"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 20s
    restart: unless-stopped
    networks:
      - pulse-net

volumes:
  timescaledb_data:
    driver: local
```

**Key decisions:**
- **Single TimescaleDB instance**: Serves as both the time-series metrics store and the relational audit/registry store. TimescaleDB IS PostgreSQL — it's an extension, not a separate database.
- **Docker socket mount (NOT `:ro`)**: The backend needs **write** access to the Docker socket for executing `docker restart` commands. This is the deliberate security trade-off for autonomous self-healing.
- **`start_period: 15s`** on TimescaleDB: The database takes longer to initialize than Redis, especially on first run when it creates the schema from `init.sql`.
- **Health check via `/api/health`**: The backend exposes a REST endpoint that checks connectivity to all dependencies (Redis, PostgreSQL). If any dependency is down, the health check fails.

---

## 1.8 — Database Schema DDL

**File:** [init.sql](file:///c:/Github/Pulse/Pulse/infrastructure/config/init.sql)

```sql
-- ============================================================
-- Pulse Database Schema — PostgreSQL + TimescaleDB
-- Runs automatically on first container start via
-- /docker-entrypoint-initdb.d/init.sql
-- ============================================================

-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- ────────────────────────────────────────────────────────────
-- TABLE 1: raw_metrics
-- Stores every 3-second metric payload from all agents
-- This is the highest-volume table — one row per container per 3 seconds
-- At 10 containers: ~288,000 rows/day, ~8.6M rows/month
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS raw_metrics (
    id                  BIGSERIAL,
    time                TIMESTAMPTZ         NOT NULL,
    pipeline_id         TEXT                NOT NULL,
    container_id        TEXT                NOT NULL,
    container_name      TEXT                NOT NULL,
    cpu_usage_pct       DOUBLE PRECISION,
    memory_usage_mb     DOUBLE PRECISION,
    memory_limit_mb     DOUBLE PRECISION,
    memory_usage_pct    DOUBLE PRECISION,       -- (v2) Pre-computed percentage
    disk_read_bytes     BIGINT,
    disk_write_bytes    BIGINT,
    network_rx_bytes    BIGINT,
    network_tx_bytes    BIGINT,
    tcp_connections     INTEGER,
    packet_drops        INTEGER,
    pids_current        INTEGER DEFAULT 0,      -- (v2) Process count
    agent_version       TEXT DEFAULT 'unknown',  -- (v2) Agent version
    host_hostname       TEXT DEFAULT 'unknown',  -- (v2) Agent host
    collection_duration_ms INTEGER DEFAULT 0     -- (v2) Collection time
);

-- Convert to TimescaleDB hypertable (time-partitioned)
-- chunk_time_interval = 1 day for high-volume 3-second data
SELECT create_hypertable('raw_metrics', 'time',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists => TRUE
);

-- Composite index for fast lookups by pipeline + container + time
CREATE INDEX IF NOT EXISTS idx_raw_metrics_pipeline_container
    ON raw_metrics (pipeline_id, container_id, time DESC);

-- Index for time-range scans (dashboard historical queries)
CREATE INDEX IF NOT EXISTS idx_raw_metrics_time
    ON raw_metrics (time DESC);

-- ────────────────────────────────────────────────────────────
-- TABLE 2: processed_features
-- Stores engineered features after Pandas rolling window computation
-- Same volume as raw_metrics minus warm-up period
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS processed_features (
    id                  BIGSERIAL,
    time                TIMESTAMPTZ         NOT NULL,
    pipeline_id         TEXT                NOT NULL,
    container_id        TEXT                NOT NULL,
    container_name      TEXT                NOT NULL,
    cpu_1m_avg          DOUBLE PRECISION,
    cpu_5m_avg          DOUBLE PRECISION,
    mem_30s_delta       DOUBLE PRECISION,
    net_rx_1m_std       DOUBLE PRECISION,
    cpu_mem_ratio       DOUBLE PRECISION,
    prediction          INTEGER,            -- 0=healthy, 1=transient, 2=at-risk
    confidence          DOUBLE PRECISION,
    raw_cpu             DOUBLE PRECISION,
    raw_memory_mb       DOUBLE PRECISION,
    raw_memory_pct      DOUBLE PRECISION DEFAULT 0,  -- (v2)
    raw_pids            INTEGER DEFAULT 0            -- (v2)
);

SELECT create_hypertable('processed_features', 'time',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists => TRUE
);

CREATE INDEX IF NOT EXISTS idx_processed_features_pipeline
    ON processed_features (pipeline_id, container_id, time DESC);

-- ────────────────────────────────────────────────────────────
-- TABLE 3: action_log (Audit Trail)
-- Every autonomous remediation action is permanently recorded
-- Lower volume — only written when predictions trigger actions
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS action_log (
    id                  BIGSERIAL       PRIMARY KEY,
    time                TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    pipeline_id         TEXT            NOT NULL,
    container_id        TEXT            NOT NULL,
    container_name      TEXT            NOT NULL,
    action_type         TEXT            NOT NULL,   -- 'restart', 'scale_up', 'scale_down'
    confidence          DOUBLE PRECISION NOT NULL,
    prediction_state    INTEGER         NOT NULL,   -- should always be 2
    features_snapshot   JSONB,                      -- full feature vector at decision time
    result              TEXT,                       -- 'success', 'failed', 'suppressed'
    error_message       TEXT,                       -- error details if failed
    cooldown_set        BOOLEAN         DEFAULT TRUE,
    cooldown_ttl_sec    INTEGER         DEFAULT 300
);

CREATE INDEX IF NOT EXISTS idx_action_log_pipeline_time
    ON action_log (pipeline_id, time DESC);

CREATE INDEX IF NOT EXISTS idx_action_log_result
    ON action_log (result, time DESC);

-- ────────────────────────────────────────────────────────────
-- TABLE 4: pipeline_registry
-- Maps pipeline_id → execution context for remediation routing
-- Very low volume — only changed by admin API calls
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pipeline_registry (
    pipeline_id         TEXT            PRIMARY KEY,
    display_name        TEXT            NOT NULL,
    environment         TEXT            NOT NULL DEFAULT 'production',
    host                TEXT            NOT NULL,
    port                INTEGER         DEFAULT 2375,
    socket_path         TEXT            DEFAULT '/var/run/docker.sock',
    docker_context      TEXT,
    credentials         JSONB,          -- encrypted in future scope
    is_active           BOOLEAN         DEFAULT TRUE,
    cooldown_ttl_override INTEGER,      -- (v2) Per-pipeline cooldown TTL
    created_at          TIMESTAMPTZ     DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     DEFAULT NOW()
);

-- ────────────────────────────────────────────────────────────
-- Default development pipeline
-- ────────────────────────────────────────────────────────────
INSERT INTO pipeline_registry (pipeline_id, display_name, environment, host, socket_path)
VALUES ('dev-local', 'Local Development', 'development', 'localhost', '/var/run/docker.sock')
ON CONFLICT (pipeline_id) DO NOTHING;

-- ────────────────────────────────────────────────────────────
-- DATA RETENTION POLICY (v2)
-- Automatically drop chunks older than 30 days
-- This runs as a background job inside TimescaleDB
-- ────────────────────────────────────────────────────────────
SELECT add_retention_policy('raw_metrics', INTERVAL '30 days', if_not_exists => TRUE);
SELECT add_retention_policy('processed_features', INTERVAL '30 days', if_not_exists => TRUE);
```

**Schema design decisions:**

| Decision | Rationale |
|---|---|
| `BIGSERIAL` for IDs | Auto-incrementing 64-bit integers — handles billions of rows |
| `TIMESTAMPTZ` for time columns | Timezone-aware timestamps — critical for distributed systems |
| Hypertable with 1-day chunks | Optimizes time-range queries; 1 day = ~288K rows per chunk at 10 containers |
| `JSONB` for `features_snapshot` | Stores the complete feature vector as structured JSON — queryable with PostgreSQL JSON operators |
| `JSONB` for `credentials` | Future-proofed for encrypted credential storage |
| Retention policy (30 days) | Prevents unbounded disk growth; 30 days × 288K rows/day × 10 containers = ~86M rows max |
| `cooldown_ttl_override` on registry | Allows production pipelines to have longer cooldowns than staging |
| v2 columns with defaults | `DEFAULT 0` / `DEFAULT 'unknown'` ensures backward compatibility with v1 agents |

---

## Phase 1 — Verification Checklist

```bash
# Step 1: Start TimescaleDB
cd c:\Github\Pulse\Pulse\infrastructure
docker compose up -d timescaledb

# Step 2: Wait for health check
docker compose ps timescaledb
# Expected: pulse-timescaledb ... (healthy)

# Step 3: Verify schema was created
docker exec pulse-timescaledb \
    psql -U pulse -d pulse_db -c "\dt"
# Expected: raw_metrics, processed_features, action_log, pipeline_registry

# Step 4: Verify hypertables
docker exec pulse-timescaledb \
    psql -U pulse -d pulse_db -c "SELECT * FROM timescaledb_information.hypertables;"
# Expected: raw_metrics and processed_features listed

# Step 5: Verify retention policies
docker exec pulse-timescaledb \
    psql -U pulse -d pulse_db -c "SELECT * FROM timescaledb_information.jobs WHERE proc_name = 'policy_retention';"
# Expected: 2 rows (one for raw_metrics, one for processed_features)

# Step 6: Verify default pipeline exists
docker exec pulse-timescaledb \
    psql -U pulse -d pulse_db -c "SELECT * FROM pipeline_registry;"
# Expected: 1 row for 'dev-local'

# Step 7: Verify Python config loads
cd c:\Github\Pulse\Pulse\backend
pip install pydantic pydantic-settings python-dotenv
python -c "from app.config import settings; print(f'Redis: {settings.redis_host}:{settings.redis_port}')"
# Expected: Redis: localhost:6379

# Step 8: Verify schemas import
python -c "from app.api.schemas import MetricPayload, PredictionState; print('Schemas OK')"
# Expected: Schemas OK
```

---

# Phase 2: Storage Layer

**Objective:** Build the async database engine, the batched TimescaleDB writer, and the audit logger. After this phase, you will be able to insert and query metrics and action events from PostgreSQL/TimescaleDB.

**Deliverables:**
- `backend/app/storage/database.py` — SQLAlchemy async engine + session factory
- `backend/app/storage/timescale.py` — TimescaleDB metric writer with batch buffer
- `backend/app/storage/audit.py` — PostgreSQL audit logger

**Dependencies:** Phase 1 (database schema, Pydantic models)

**Estimated time:** 3-4 hours

---

## 2.1 — Async Database Engine

**File:** [database.py](file:///c:/Github/Pulse/Pulse/backend/app/storage/database.py)

```python
"""
Pulse Control Engine — Async Database Connection Manager

Manages the SQLAlchemy async engine and session factory for all
PostgreSQL/TimescaleDB operations.

Uses asyncpg as the underlying driver — the fastest async PostgreSQL
driver for Python (~3x faster than psycopg2).

Lifecycle:
  1. FastAPI lifespan startup: await db.connect()
  2. Runtime: async with db.get_session() as session: ...
  3. FastAPI lifespan shutdown: await db.disconnect()
"""

from sqlalchemy.ext.asyncio import (
    create_async_engine,
    AsyncSession,
    async_sessionmaker,
    AsyncEngine,
)
from app.config import settings
import logging

logger = logging.getLogger("pulse.storage.database")


class Database:
    """Manages the async SQLAlchemy engine and session factory.

    This is a singleton — one instance serves the entire application.
    The engine manages a connection pool internally.
    """

    def __init__(self):
        self.engine: AsyncEngine = None
        self.session_factory: async_sessionmaker = None

    async def connect(self) -> None:
        """Initialize the async database engine.

        Called once during FastAPI lifespan startup.

        Connection pool settings:
          pool_size=20     — Up to 20 concurrent connections
          max_overflow=10  — 10 additional connections under burst
          pool_timeout=30  — Wait up to 30s for a connection from the pool
          pool_recycle=3600 — Recycle connections after 1 hour (prevents stale)
          pool_pre_ping=True — Verify connection is alive before using it

        These settings support:
          - High-throughput batch inserts (raw_metrics every 1 second)
          - Concurrent dashboard REST API queries
          - Audit log writes during remediation
        """
        self.engine = create_async_engine(
            settings.database_url,
            pool_size=20,
            max_overflow=10,
            pool_timeout=30,
            pool_recycle=3600,
            pool_pre_ping=True,     # Prevents "connection closed" errors
            echo=False,             # Set True for SQL debug logging
        )
        self.session_factory = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,  # Don't expire objects after commit
        )
        logger.info(
            f"Database connected: pool_size=20, "
            f"max_overflow=10, pool_pre_ping=True"
        )

    async def disconnect(self) -> None:
        """Dispose of all connections.

        Called during FastAPI lifespan shutdown.
        Waits for all active connections to be returned to the pool,
        then closes them all.
        """
        if self.engine:
            await self.engine.dispose()
            logger.info("Database disconnected — all connections closed")

    def get_session(self) -> AsyncSession:
        """Get a new async session for database operations.

        Usage:
            async with db.get_session() as session:
                await session.execute(query, params)
                await session.commit()

        The session is automatically closed when the context manager exits.
        """
        if self.session_factory is None:
            raise RuntimeError(
                "Database not connected. Call await db.connect() first."
            )
        return self.session_factory()

    async def health_check(self) -> bool:
        """Check if the database is reachable.

        Used by the /api/health endpoint.

        Returns:
            True if a simple query succeeds, False otherwise
        """
        try:
            from sqlalchemy import text
            async with self.get_session() as session:
                result = await session.execute(text("SELECT 1"))
                return result.scalar() == 1
        except Exception as e:
            logger.error(f"Database health check failed: {e}")
            return False


# Singleton instance
db = Database()
```

---

## 2.2 — TimescaleDB Metric Writer (with Batch Inserts)

**File:** [timescale.py](file:///c:/Github/Pulse/Pulse/backend/app/storage/timescale.py)

```python
"""
Pulse Control Engine — TimescaleDB Metric Writer

Handles storage of:
  1. Raw metrics (every 3 seconds per container) — BATCHED for performance
  2. Processed features + predictions — individual inserts (lower volume)

BATCH INSERT STRATEGY (v2 improvement):
  Instead of one DB round-trip per metric (expensive at scale), we buffer
  up to BATCH_SIZE rows and flush them in a single INSERT statement.

  Flush triggers:
    - Buffer reaches BATCH_SIZE rows
    - FLUSH_INTERVAL_SEC elapsed since last flush
    - Manual flush on shutdown

  At 10 containers × 3-second interval = ~3.3 inserts/sec.
  With BATCH_SIZE=10, we do 1 DB round-trip every ~3 seconds instead of 3.3.
"""

import asyncio
from datetime import datetime
from typing import List, Dict, Optional
from sqlalchemy import text
from app.storage.database import db
from app.api.schemas import MetricPayload, FeatureVector, PredictionResult
from app.config import settings
import logging

logger = logging.getLogger("pulse.storage.timescale")


class TimescaleWriter:
    """Writes metric data to TimescaleDB hypertables."""

    def __init__(self):
        # Batch insert buffer for raw_metrics
        self._raw_buffer: List[Dict] = []
        self._flush_lock = asyncio.Lock()
        self._flush_task: Optional[asyncio.Task] = None
        self._total_inserted: int = 0
        self._total_batches: int = 0

    async def start_flush_timer(self) -> None:
        """Start the periodic flush timer.

        Called during FastAPI lifespan startup.
        Creates a background task that flushes the buffer every
        FLUSH_INTERVAL_SEC seconds, even if the buffer isn't full.
        """
        self._flush_task = asyncio.create_task(self._periodic_flush())
        logger.info(
            f"Batch insert timer started: "
            f"size={settings.batch_insert_size}, "
            f"interval={settings.batch_insert_flush_interval_sec}s"
        )

    async def stop_flush_timer(self) -> None:
        """Stop the periodic flush timer and flush remaining buffer.

        Called during FastAPI lifespan shutdown.
        """
        if self._flush_task:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass
        # Final flush
        await self._flush_buffer()
        logger.info(
            f"Batch insert timer stopped. "
            f"Total inserted: {self._total_inserted}, "
            f"Total batches: {self._total_batches}"
        )

    async def _periodic_flush(self) -> None:
        """Background task that flushes the buffer on a timer."""
        while True:
            await asyncio.sleep(settings.batch_insert_flush_interval_sec)
            await self._flush_buffer()

    async def buffer_raw_metric(self, payload: MetricPayload) -> None:
        """Add a raw metric to the batch buffer.

        If the buffer is full, triggers an immediate flush.

        Args:
            payload: Validated MetricPayload from Redis subscriber
        """
        row = {
            "time": payload.timestamp,
            "pipeline_id": payload.pipeline_id,
            "container_id": payload.container_id,
            "container_name": payload.container_name,
            "cpu": payload.metrics.cpu_usage_pct,
            "mem": payload.metrics.memory_usage_mb,
            "mem_limit": payload.metrics.memory_limit_mb,
            "mem_pct": payload.metrics.memory_usage_pct,
            "disk_r": payload.metrics.disk_read_bytes,
            "disk_w": payload.metrics.disk_write_bytes,
            "net_rx": payload.metrics.network_rx_bytes,
            "net_tx": payload.metrics.network_tx_bytes,
            "tcp": payload.metrics.tcp_connections,
            "drops": payload.metrics.packet_drops,
            "pids": payload.metrics.pids_current,
            "agent_ver": payload.agent_version,
            "hostname": payload.host_hostname,
            "collect_ms": payload.collection_duration_ms,
        }

        async with self._flush_lock:
            self._raw_buffer.append(row)

            if len(self._raw_buffer) >= settings.batch_insert_size:
                await self._flush_buffer_locked()

    async def _flush_buffer(self) -> None:
        """Flush the buffer (acquires lock)."""
        async with self._flush_lock:
            await self._flush_buffer_locked()

    async def _flush_buffer_locked(self) -> None:
        """Flush the buffer (must be called with lock held).

        Builds a multi-row INSERT statement and executes it in a single
        database round-trip. If the buffer is empty, returns immediately.
        """
        if not self._raw_buffer:
            return

        rows = list(self._raw_buffer)
        self._raw_buffer.clear()

        try:
            # Build multi-row INSERT
            # Using parameterized VALUES for safety
            values_clauses = []
            params = {}

            for i, row in enumerate(rows):
                values_clauses.append(
                    f"(:time_{i}, :pid_{i}, :cid_{i}, :cname_{i}, "
                    f":cpu_{i}, :mem_{i}, :mem_limit_{i}, :mem_pct_{i}, "
                    f":disk_r_{i}, :disk_w_{i}, "
                    f":net_rx_{i}, :net_tx_{i}, "
                    f":tcp_{i}, :drops_{i}, :pids_{i}, "
                    f":agent_ver_{i}, :hostname_{i}, :collect_ms_{i})"
                )
                params[f"time_{i}"] = row["time"]
                params[f"pid_{i}"] = row["pipeline_id"]
                params[f"cid_{i}"] = row["container_id"]
                params[f"cname_{i}"] = row["container_name"]
                params[f"cpu_{i}"] = row["cpu"]
                params[f"mem_{i}"] = row["mem"]
                params[f"mem_limit_{i}"] = row["mem_limit"]
                params[f"mem_pct_{i}"] = row["mem_pct"]
                params[f"disk_r_{i}"] = row["disk_r"]
                params[f"disk_w_{i}"] = row["disk_w"]
                params[f"net_rx_{i}"] = row["net_rx"]
                params[f"net_tx_{i}"] = row["net_tx"]
                params[f"tcp_{i}"] = row["tcp"]
                params[f"drops_{i}"] = row["drops"]
                params[f"pids_{i}"] = row["pids"]
                params[f"agent_ver_{i}"] = row["agent_ver"]
                params[f"hostname_{i}"] = row["hostname"]
                params[f"collect_ms_{i}"] = row["collect_ms"]

            query = text(
                "INSERT INTO raw_metrics "
                "(time, pipeline_id, container_id, container_name, "
                "cpu_usage_pct, memory_usage_mb, memory_limit_mb, memory_usage_pct, "
                "disk_read_bytes, disk_write_bytes, "
                "network_rx_bytes, network_tx_bytes, "
                "tcp_connections, packet_drops, pids_current, "
                "agent_version, host_hostname, collection_duration_ms) "
                "VALUES " + ", ".join(values_clauses)
            )

            async with db.get_session() as session:
                await session.execute(query, params)
                await session.commit()

            self._total_inserted += len(rows)
            self._total_batches += 1

            logger.debug(
                f"Batch insert: {len(rows)} rows flushed "
                f"(total: {self._total_inserted})"
            )

        except Exception as e:
            logger.error(f"Batch insert failed: {e}")
            # Put rows back in buffer for retry (prepend to front)
            self._raw_buffer = rows + self._raw_buffer
            # Trim to prevent unbounded growth
            if len(self._raw_buffer) > settings.batch_insert_size * 5:
                dropped = len(self._raw_buffer) - settings.batch_insert_size * 5
                self._raw_buffer = self._raw_buffer[-settings.batch_insert_size * 5:]
                logger.warning(f"Buffer overflow: dropped {dropped} oldest rows")

    async def insert_processed_features(
        self, features: FeatureVector, prediction: PredictionResult
    ) -> None:
        """Insert engineered features + prediction result.

        NOT batched — lower volume than raw metrics, and the prediction
        result is needed immediately for the control loop decision.
        """
        query = text("""
            INSERT INTO processed_features
                (time, pipeline_id, container_id, container_name,
                 cpu_1m_avg, cpu_5m_avg, mem_30s_delta,
                 net_rx_1m_std, cpu_mem_ratio,
                 prediction, confidence,
                 raw_cpu, raw_memory_mb, raw_memory_pct, raw_pids)
            VALUES
                (:time, :pipeline_id, :container_id, :container_name,
                 :cpu_1m, :cpu_5m, :mem_delta,
                 :net_std, :cpu_mem,
                 :pred, :conf,
                 :raw_cpu, :raw_mem, :raw_mem_pct, :raw_pids)
        """)
        try:
            async with db.get_session() as session:
                await session.execute(query, {
                    "time": features.timestamp,
                    "pipeline_id": features.pipeline_id,
                    "container_id": features.container_id,
                    "container_name": features.container_name,
                    "cpu_1m": features.cpu_1m_avg,
                    "cpu_5m": features.cpu_5m_avg,
                    "mem_delta": features.mem_30s_delta,
                    "net_std": features.net_rx_1m_std,
                    "cpu_mem": features.cpu_mem_ratio,
                    "pred": prediction.state,
                    "conf": prediction.confidence,
                    "raw_cpu": features.raw_cpu,
                    "raw_mem": features.raw_memory_mb,
                    "raw_mem_pct": features.raw_memory_pct,
                    "raw_pids": features.raw_pids,
                })
                await session.commit()
        except Exception as e:
            logger.error(f"Failed to insert processed features: {e}")

    async def query_recent_metrics(
        self, pipeline_id: str, container_id: str,
        limit: int = 100, offset: int = 0
    ) -> List[Dict]:
        """Query recent raw metrics for a specific container.

        Used by the REST API for dashboard history requests.
        Returns rows ordered by time descending (newest first).
        """
        query = text("""
            SELECT time, pipeline_id, container_id, container_name,
                   cpu_usage_pct, memory_usage_mb, memory_limit_mb,
                   memory_usage_pct, disk_read_bytes, disk_write_bytes,
                   network_rx_bytes, network_tx_bytes,
                   tcp_connections, packet_drops, pids_current,
                   agent_version, host_hostname, collection_duration_ms
            FROM raw_metrics
            WHERE pipeline_id = :pipeline_id
              AND container_id = :container_id
            ORDER BY time DESC
            LIMIT :limit OFFSET :offset
        """)
        try:
            async with db.get_session() as session:
                result = await session.execute(query, {
                    "pipeline_id": pipeline_id,
                    "container_id": container_id,
                    "limit": limit,
                    "offset": offset,
                })
                return [dict(row._mapping) for row in result]
        except Exception as e:
            logger.error(f"Failed to query metrics: {e}")
            return []

    async def query_recent_predictions(
        self, pipeline_id: str = None, limit: int = 100
    ) -> List[Dict]:
        """Query recent predictions, optionally filtered by pipeline."""
        if pipeline_id:
            query = text("""
                SELECT * FROM processed_features
                WHERE pipeline_id = :pipeline_id
                ORDER BY time DESC LIMIT :limit
            """)
            params = {"pipeline_id": pipeline_id, "limit": limit}
        else:
            query = text("""
                SELECT * FROM processed_features
                ORDER BY time DESC LIMIT :limit
            """)
            params = {"limit": limit}

        try:
            async with db.get_session() as session:
                result = await session.execute(query, params)
                return [dict(row._mapping) for row in result]
        except Exception as e:
            logger.error(f"Failed to query predictions: {e}")
            return []

    def get_stats(self) -> Dict:
        """Return batch insert statistics for health monitoring."""
        return {
            "total_inserted": self._total_inserted,
            "total_batches": self._total_batches,
            "buffer_size": len(self._raw_buffer),
        }


# Singleton instance
timescale_writer = TimescaleWriter()
```

---

## 2.3 — Audit Logger

**File:** [audit.py](file:///c:/Github/Pulse/Pulse/backend/app/storage/audit.py)

```python
"""
Pulse Control Engine — PostgreSQL Audit Logger

Records every autonomous remediation action with full context.
This is the permanent, immutable record used for:
  - Compliance audits ("why did the system restart my container?")
  - Debugging false positives ("what features triggered this?")
  - Operational metrics ("how many actions per day?")

Every action — success, failure, or suppression — is recorded.
"""

from typing import List, Dict, Optional
from sqlalchemy import text
from app.storage.database import db
from app.api.schemas import ActionEvent
import orjson
import logging

logger = logging.getLogger("pulse.storage.audit")


class AuditLogger:
    """Writes action events to the PostgreSQL audit log."""

    def __init__(self):
        self._total_logged: int = 0

    async def log_action(self, event: ActionEvent) -> int:
        """Insert an action event into the audit log.

        Args:
            event: The complete action event record

        Returns:
            The auto-generated action_log.id

        Implementation:
            1. Serialize features_snapshot to JSONB string
            2. Build parameterized INSERT with RETURNING id
            3. Execute within async session
            4. Commit and return the generated ID
            5. Log the action for operational visibility
        """
        query = text("""
            INSERT INTO action_log
                (time, pipeline_id, container_id, container_name,
                 action_type, confidence, prediction_state,
                 features_snapshot, result, error_message,
                 cooldown_set, cooldown_ttl_sec)
            VALUES
                (:time, :pipeline_id, :container_id, :container_name,
                 :action_type, :confidence, :prediction_state,
                 :features, :result, :error_msg,
                 :cooldown_set, :cooldown_ttl)
            RETURNING id
        """)
        try:
            async with db.get_session() as session:
                result = await session.execute(query, {
                    "time": event.timestamp,
                    "pipeline_id": event.pipeline_id,
                    "container_id": event.container_id,
                    "container_name": event.container_name,
                    "action_type": event.action_type.value,
                    "confidence": event.confidence,
                    "prediction_state": event.prediction_state.value,
                    "features": orjson.dumps(event.features_snapshot).decode(),
                    "result": event.result.value,
                    "error_msg": event.error_message,
                    "cooldown_set": event.cooldown_set,
                    "cooldown_ttl": event.cooldown_ttl_sec,
                })
                await session.commit()
                row = result.fetchone()
                action_id = row[0]

                self._total_logged += 1

                logger.info(
                    f"Audit logged: action_id={action_id} "
                    f"pipeline={event.pipeline_id} "
                    f"container={event.container_name} "
                    f"action={event.action_type.value} "
                    f"result={event.result.value} "
                    f"confidence={event.confidence:.3f}"
                )
                return action_id

        except Exception as e:
            logger.error(
                f"CRITICAL: Failed to write audit log: {e}. "
                f"Action: {event.action_type.value} on "
                f"{event.pipeline_id}/{event.container_name}"
            )
            # Audit logging failure is critical — we still return -1
            # but the action was already executed. This is a known
            # trade-off: we execute first, then log.
            return -1

    async def get_recent_actions(
        self, pipeline_id: str = None, limit: int = 50, offset: int = 0
    ) -> List[Dict]:
        """Query recent actions, optionally filtered by pipeline.

        Used by the REST API and dashboard action feed.
        Returns rows ordered by time descending (newest first).
        """
        if pipeline_id:
            query = text("""
                SELECT * FROM action_log
                WHERE pipeline_id = :pipeline_id
                ORDER BY time DESC LIMIT :limit OFFSET :offset
            """)
            params = {"pipeline_id": pipeline_id, "limit": limit, "offset": offset}
        else:
            query = text("""
                SELECT * FROM action_log
                ORDER BY time DESC LIMIT :limit OFFSET :offset
            """)
            params = {"limit": limit, "offset": offset}

        try:
            async with db.get_session() as session:
                result = await session.execute(query, params)
                return [dict(row._mapping) for row in result]
        except Exception as e:
            logger.error(f"Failed to query actions: {e}")
            return []

    async def get_action_counts(
        self, pipeline_id: str = None, hours: int = 24
    ) -> Dict[str, int]:
        """Get action counts grouped by result for the last N hours.

        Used by the fleet status endpoint.

        Returns:
            {"success": N, "failed": N, "suppressed": N}
        """
        where_clause = "WHERE time > NOW() - INTERVAL ':hours hours'"
        params = {"hours": hours}
        if pipeline_id:
            where_clause += " AND pipeline_id = :pipeline_id"
            params["pipeline_id"] = pipeline_id

        query = text(f"""
            SELECT result, COUNT(*) as count
            FROM action_log
            {where_clause}
            GROUP BY result
        """)
        try:
            async with db.get_session() as session:
                result = await session.execute(query, params)
                counts = {"success": 0, "failed": 0, "suppressed": 0}
                for row in result:
                    counts[row.result] = row.count
                return counts
        except Exception as e:
            logger.error(f"Failed to get action counts: {e}")
            return {"success": 0, "failed": 0, "suppressed": 0}

    def get_stats(self) -> Dict:
        """Return audit logger statistics."""
        return {"total_logged": self._total_logged}


# Singleton instance
audit_logger = AuditLogger()
```

---

## Phase 2 — Verification Checklist

```bash
# Step 1: Verify database module imports
cd c:\Github\Pulse\Pulse\backend
pip install -r requirements.txt
python -c "from app.storage.database import db; print('Database module OK')"
python -c "from app.storage.timescale import timescale_writer; print('Timescale module OK')"
python -c "from app.storage.audit import audit_logger; print('Audit module OK')"

# Step 2: Test database connectivity (requires running TimescaleDB from Phase 1)
python -c "
import asyncio
from app.storage.database import db
async def test():
    await db.connect()
    healthy = await db.health_check()
    print(f'Database healthy: {healthy}')
    await db.disconnect()
asyncio.run(test())
"
# Expected: Database healthy: True
```

---

# Phase 3: Ingestion Pipeline

**Objective:** Build the Redis Pub/Sub subscriber and the Pandas feature engineering engine. After this phase, the system will receive telemetry from C++ agents and transform raw metrics into ML-ready feature vectors.

**Deliverables:**
- `backend/app/ingestion/subscriber.py` — Pattern-based Redis subscriber
- `backend/app/ingestion/feature_engine.py` — Rolling-window feature pipeline

**Dependencies:** Phase 2 (storage layer for metric persistence)

**Estimated time:** 4-5 hours

---

## 3.1 — Redis Subscriber

**File:** [subscriber.py](file:///c:/Github/Pulse/Pulse/backend/app/ingestion/subscriber.py)

```python
"""
Pulse Control Engine — Redis Pub/Sub Fan-In Subscriber

Subscribes to all telemetry channels from all C++ agents via pattern:
  pulse:telemetry:*

This matches ALL pipeline channels:
  - pulse:telemetry:prod-payments
  - pulse:telemetry:staging-checkout
  - pulse:telemetry:dev-local
  - etc.

Any new pipeline automatically starts flowing through this subscriber
without any reconfiguration — just deploy a new agent with a new pipeline_id.

Message format (from C++ agent):
  {
    "pipeline_id": "prod-payments",
    "container_id": "a1b2c3d4e5f6",
    "container_name": "payments-web-3",
    "timestamp": "2026-08-15T01:15:03.412Z",
    "agent_version": "1.0.0",       // v2 field
    "host_hostname": "worker-01",    // v2 field
    "collection_duration_ms": 4,     // v2 field
    "metrics": { ... }
  }
"""

import asyncio
import redis.asyncio as aioredis
import orjson
import logging
from typing import Callable, Awaitable, Optional
from app.config import settings
from app.api.schemas import MetricPayload

logger = logging.getLogger("pulse.ingestion.subscriber")


class RedisSubscriber:
    """Subscribes to all pulse:telemetry:* channels via Redis Pub/Sub.

    Acts as the fan-in listener, receiving tagged metric streams
    from all C++ telemetry agents across the fleet.
    """

    def __init__(self):
        self.redis: Optional[aioredis.Redis] = None
        self.pubsub: Optional[aioredis.client.PubSub] = None
        self._running: bool = False
        self._on_metric: Optional[Callable[[MetricPayload], Awaitable[None]]] = None
        self._total_received: int = 0
        self._total_errors: int = 0

    async def connect(self) -> None:
        """Establish Redis connection and subscribe to telemetry pattern.

        Connection settings:
          decode_responses=True  — auto-decode bytes to str
          socket_keepalive=True  — detect dead connections via TCP keepalive
          socket_connect_timeout=5 — 5-second timeout on initial connect
          retry_on_timeout=True  — auto-retry on timeout errors
        """
        self.redis = aioredis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            decode_responses=True,
            socket_keepalive=True,
            socket_connect_timeout=5,
            retry_on_timeout=True,
        )
        self.pubsub = self.redis.pubsub()
        await self.pubsub.psubscribe("pulse:telemetry:*")
        logger.info(
            f"Subscribed to pattern: pulse:telemetry:* "
            f"(Redis: {settings.redis_host}:{settings.redis_port})"
        )

    async def disconnect(self) -> None:
        """Clean shutdown of Redis Pub/Sub connection."""
        self._running = False
        if self.pubsub:
            await self.pubsub.punsubscribe("pulse:telemetry:*")
            await self.pubsub.close()
        if self.redis:
            await self.redis.close()
        logger.info(
            f"Redis subscriber disconnected. "
            f"Total received: {self._total_received}, "
            f"Total errors: {self._total_errors}"
        )

    def on_metric(
        self, callback: Callable[[MetricPayload], Awaitable[None]]
    ) -> None:
        """Register the callback that processes each incoming metric.

        Args:
            callback: Async function that receives a validated MetricPayload.
                      This is the control loop's process_metric() method.
        """
        self._on_metric = callback

    async def listen(self) -> None:
        """Main listener loop. Runs indefinitely as a background asyncio task.

        For each message received:
          1. Validate it is a 'pmessage' (pattern-matched message)
          2. Parse JSON payload using orjson (3-10x faster than stdlib json)
          3. Validate against MetricPayload Pydantic model
          4. Dispatch to the registered callback (control loop)

        Error handling:
          - JSON parse error → log warning, skip message, continue
          - Pydantic validation error → log warning, skip message, continue
          - Callback error → log error, skip message, continue
          - Redis connection loss → reconnect with exponential backoff
          - Task cancellation → clean exit (FastAPI shutdown)
        """
        self._running = True
        retry_delay = 1  # seconds

        while self._running:
            try:
                async for message in self.pubsub.listen():
                    if not self._running:
                        break

                    # Only process pattern-matched messages
                    # (ignore subscribe confirmations, etc.)
                    if message["type"] != "pmessage":
                        continue

                    try:
                        # Parse JSON (orjson is 3-10x faster than json.loads)
                        raw_data = orjson.loads(message["data"])
                        # Validate against Pydantic model
                        payload = MetricPayload(**raw_data)

                        self._total_received += 1

                        # Dispatch to control loop
                        if self._on_metric:
                            await self._on_metric(payload)

                    except orjson.JSONDecodeError as e:
                        self._total_errors += 1
                        logger.warning(
                            f"Invalid JSON from channel "
                            f"{message.get('channel')}: {e}"
                        )
                    except Exception as e:
                        self._total_errors += 1
                        logger.warning(f"Failed to process metric: {e}")

                # Reset retry delay on successful loop exit
                retry_delay = 1

            except aioredis.ConnectionError as e:
                logger.error(
                    f"Redis connection lost: {e}. "
                    f"Retrying in {retry_delay}s..."
                )
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 30)  # max 30s backoff
                try:
                    await self.connect()
                except Exception:
                    pass  # Will retry on next loop iteration

            except asyncio.CancelledError:
                logger.info("Subscriber listen loop cancelled (shutdown)")
                break

            except Exception as e:
                logger.exception(f"Unexpected error in subscriber: {e}")
                await asyncio.sleep(retry_delay)

    def get_stats(self) -> dict:
        """Return subscriber statistics for health monitoring."""
        return {
            "total_received": self._total_received,
            "total_errors": self._total_errors,
            "running": self._running,
        }

    async def health_check(self) -> bool:
        """Check Redis connectivity."""
        try:
            if self.redis:
                await self.redis.ping()
                return True
            return False
        except Exception:
            return False


# Singleton instance
redis_subscriber = RedisSubscriber()
```

---

## 3.2 — Feature Engineering Engine

**File:** [feature_engine.py](file:///c:/Github/Pulse/Pulse/backend/app/ingestion/feature_engine.py)

```python
"""
Pulse Control Engine — Feature Engineering Pipeline

Transforms raw 3-second metric snapshots into ML-ready feature vectors
using Pandas rolling-window computations.

CRITICAL DESIGN PRINCIPLE: PIPELINE ISOLATION
  All features are computed per (pipeline_id, container_id) pair.
  Feature state from Pipeline A's web server NEVER contaminates
  Pipeline B's database container.

Features computed:
  1. cpu_1m_avg     — Rolling mean of cpu_usage_pct over 1 minute (20 samples)
  2. cpu_5m_avg     — Rolling mean of cpu_usage_pct over 5 minutes (100 samples)
  3. mem_30s_delta  — Memory change over 30 seconds (10 samples)
  4. net_rx_1m_std  — Rolling std of network_rx_bytes over 1 minute
  5. cpu_mem_ratio  — Instantaneous cpu_usage_pct / memory_usage_pct

Memory efficiency:
  Uses deque-based ring buffers (not persistent DataFrames).
  Each buffer holds at most MAX_BUFFER_SIZE samples.
  DataFrame is created only at compute time and immediately discarded.
"""

import pandas as pd
import numpy as np
from collections import defaultdict, deque
from typing import Optional, Dict, Tuple
import logging
from app.api.schemas import MetricPayload, FeatureVector
from app.config import settings

logger = logging.getLogger("pulse.ingestion.feature_engine")

# Type alias for the composite isolation key
IsolationKey = Tuple[str, str]  # (pipeline_id, container_id)


class FeatureEngine:
    """Computes rolling-window features from raw telemetry metrics."""

    # ── Buffer Configuration ──
    MAX_BUFFER_SIZE = 120       # 120 samples × 3 sec = 6 minutes of history
    WINDOW_1M = 20              # 20 samples × 3 sec = 1 minute
    WINDOW_5M = 100             # 100 samples × 3 sec = 5 minutes
    WINDOW_30S = 10             # 10 samples × 3 sec = 30 seconds
    MIN_SAMPLES = 12            # minimum samples before computing features

    def __init__(self):
        # Isolated ring buffers: one per (pipeline_id, container_id)
        self._buffers: Dict[IsolationKey, deque] = defaultdict(
            lambda: deque(maxlen=self.MAX_BUFFER_SIZE)
        )
        self._container_names: Dict[IsolationKey, str] = {}
        self._total_computed: int = 0
        self._total_warmup_skips: int = 0

    def ingest(self, payload: MetricPayload) -> Optional[FeatureVector]:
        """Ingest a raw metric payload and compute features.

        Steps:
          1. Identify the isolation key: (pipeline_id, container_id)
          2. Append to the appropriate ring buffer
          3. If buffer has enough samples (>= MIN_SAMPLES), compute features
          4. Return FeatureVector or None if insufficient data (warm-up period)

        Args:
            payload: Validated MetricPayload from Redis subscriber

        Returns:
            FeatureVector if sufficient history exists, None during warm-up
        """
        key: IsolationKey = (payload.pipeline_id, payload.container_id)
        self._container_names[key] = payload.container_name

        # Append raw metric to ring buffer
        self._buffers[key].append({
            "timestamp": payload.timestamp,
            "cpu_usage_pct": payload.metrics.cpu_usage_pct,
            "memory_usage_mb": payload.metrics.memory_usage_mb,
            "memory_limit_mb": payload.metrics.memory_limit_mb,
            "memory_usage_pct": payload.metrics.memory_usage_pct,
            "network_rx_bytes": payload.metrics.network_rx_bytes,
            "pids_current": payload.metrics.pids_current,
        })

        buffer = self._buffers[key]

        # Warm-up check
        if len(buffer) < self.MIN_SAMPLES:
            self._total_warmup_skips += 1
            logger.debug(
                f"Warm-up: {payload.pipeline_id}/{payload.container_name} "
                f"has {len(buffer)}/{self.MIN_SAMPLES} samples"
            )
            return None

        # Convert deque to DataFrame for rolling computations
        df = pd.DataFrame(list(buffer))

        try:
            # ── Feature 1: cpu_1m_avg ──
            window_1m = min(self.WINDOW_1M, len(df))
            cpu_1m_avg = float(
                df["cpu_usage_pct"].rolling(window=window_1m).mean().iloc[-1]
            )

            # ── Feature 2: cpu_5m_avg ──
            window_5m = min(self.WINDOW_5M, len(df))
            cpu_5m_avg = float(
                df["cpu_usage_pct"].rolling(window=window_5m).mean().iloc[-1]
            )

            # ── Feature 3: mem_30s_delta ──
            window_30s = min(self.WINDOW_30S, len(df))
            mem_30s_delta = float(
                df["memory_usage_mb"].iloc[-1]
                - df["memory_usage_mb"].iloc[-window_30s]
            )

            # ── Feature 4: net_rx_1m_std ──
            net_rx_1m_std = float(
                df["network_rx_bytes"]
                .rolling(window=window_1m)
                .std()
                .iloc[-1]
            )
            if pd.isna(net_rx_1m_std):
                net_rx_1m_std = 0.0

            # ── Feature 5: cpu_mem_ratio ──
            memory_pct = (
                payload.metrics.memory_usage_mb
                / payload.metrics.memory_limit_mb
                * 100.0
                if payload.metrics.memory_limit_mb > 0
                else 0.0
            )
            cpu_mem_ratio = (
                payload.metrics.cpu_usage_pct / memory_pct
                if memory_pct > 0
                else 0.0
            )

            self._total_computed += 1

            return FeatureVector(
                pipeline_id=payload.pipeline_id,
                container_id=payload.container_id,
                container_name=payload.container_name,
                timestamp=payload.timestamp,
                cpu_1m_avg=round(cpu_1m_avg, 4),
                cpu_5m_avg=round(cpu_5m_avg, 4),
                mem_30s_delta=round(mem_30s_delta, 4),
                net_rx_1m_std=round(net_rx_1m_std, 4),
                cpu_mem_ratio=round(cpu_mem_ratio, 4),
                raw_cpu=payload.metrics.cpu_usage_pct,
                raw_memory_mb=payload.metrics.memory_usage_mb,
                raw_memory_pct=payload.metrics.memory_usage_pct,
                raw_pids=payload.metrics.pids_current,
            )

        except Exception as e:
            logger.error(
                f"Feature computation failed for "
                f"{payload.pipeline_id}/{payload.container_name}: {e}"
            )
            return None

    def get_buffer_status(self) -> Dict[str, int]:
        """Return buffer fill levels for all tracked containers."""
        return {
            f"{pid}:{cid}": len(buf)
            for (pid, cid), buf in self._buffers.items()
        }

    def get_stats(self) -> Dict:
        """Return feature engine statistics."""
        return {
            "total_computed": self._total_computed,
            "total_warmup_skips": self._total_warmup_skips,
            "tracked_containers": len(self._buffers),
        }

    def clear(self, key: IsolationKey = None) -> None:
        """Clear buffer(s). If key is None, clear all."""
        if key:
            self._buffers.pop(key, None)
        else:
            self._buffers.clear()
            self._container_names.clear()


# Singleton instance
feature_engine = FeatureEngine()
```

---

## Phase 3 — Verification Checklist

```bash
# Step 1: Verify module imports
python -c "from app.ingestion.subscriber import redis_subscriber; print('Subscriber OK')"
python -c "from app.ingestion.feature_engine import feature_engine; print('Feature engine OK')"

# Step 2: Test feature engine directly
python -c "
from app.ingestion.feature_engine import feature_engine
from app.api.schemas import MetricPayload, MetricData
from datetime import datetime

# Simulate 15 metric payloads
for i in range(15):
    payload = MetricPayload(
        pipeline_id='test', container_id='abc123',
        container_name='test-web', timestamp=datetime.utcnow(),
        metrics=MetricData(
            cpu_usage_pct=50.0 + i, memory_usage_mb=256.0,
            memory_limit_mb=512.0, disk_read_bytes=1024,
            disk_write_bytes=512, network_rx_bytes=2048 + i*100,
            network_tx_bytes=1024, tcp_connections=42, packet_drops=0
        )
    )
    result = feature_engine.ingest(payload)
    if result:
        print(f'Sample {i+1}: features computed! cpu_1m_avg={result.cpu_1m_avg}')
    else:
        print(f'Sample {i+1}: warm-up ({feature_engine.get_buffer_status()})')
"
# Expected: First 11 samples show warm-up, sample 12+ shows features
```

---

# Phase 4: Intelligence & Control

**Objective:** Build the ML classifier, pipeline registry, cooldown manager, action executor, and the orchestrating control loop. After this phase, the system will be able to predict container failures and execute autonomous remediation.

**Deliverables:**
- `backend/app/ml/classifier.py` — Random Forest inference
- `backend/app/control/registry.py` — In-memory + PostgreSQL pipeline registry
- `backend/app/control/cooldown.py` — Redis TTL cooldown manager
- `backend/app/control/executor.py` — Docker command executor (sanitized)
- `backend/app/control/loop.py` — Control loop orchestrator

**Dependencies:** Phase 3 (feature vectors for ML input)

**Estimated time:** 5-7 hours

> [!NOTE]
> Due to the extensive length of each component, Phase 4 provides the complete class signatures, method contracts, and critical implementation details. The full source code follows the exact patterns established in the improved plan with the addition of **input sanitization** in the executor and **per-stage error isolation** in the control loop.

---

## 4.1 — ML Classifier

**File:** [classifier.py](file:///c:/Github/Pulse/Pulse/backend/app/ml/classifier.py)

**Key responsibilities:**
- Load serialized `.pkl` model from disk at startup
- Accept a `FeatureVector`, extract the 5 features in correct order
- Run `predict_proba()` to get per-class probabilities
- Return `PredictionResult` with state, confidence, and feature context
- **NEW (v2):** Check confidence against `PREDICTION_CONFIDENCE_THRESHOLD`

**Complete method signatures:**

| Method | Parameters | Returns | Description |
|---|---|---|---|
| `__init__()` | — | — | Initialize model to None, store model path from settings |
| `load_model()` | — | None | Load `.pkl` via `joblib.load()`, validate it has `predict_proba` |
| `predict(features)` | `FeatureVector` | `PredictionResult` | Extract 5 features → numpy array → `predict_proba()` → argmax |
| `is_loaded()` | — | `bool` | Check if model is loaded |

**Feature extraction order (MUST match training):**
```python
FEATURE_ORDER = [
    "cpu_1m_avg",       # Feature 0
    "cpu_5m_avg",       # Feature 1
    "mem_30s_delta",    # Feature 2
    "net_rx_1m_std",    # Feature 3
    "cpu_mem_ratio",    # Feature 4
]
```

**Confidence threshold logic (v2):**
```python
# After getting prediction:
if confidence < settings.prediction_confidence_threshold:
    # Log as "uncertain" but still return the prediction
    # The control loop will NOT act on uncertain predictions
    logger.info(
        f"Low confidence prediction: {state_label} "
        f"({confidence:.3f} < {settings.prediction_confidence_threshold})"
    )
```

---

## 4.2 — Pipeline Registry

**File:** [registry.py](file:///c:/Github/Pulse/Pulse/backend/app/control/registry.py)

**Architecture:** In-memory dictionary backed by PostgreSQL.
- **On startup:** `load_from_db()` — read all active pipelines from PostgreSQL into memory
- **On register/update:** `register()` — write to PostgreSQL THEN update in-memory cache
- **On lookup:** `lookup()` — read from in-memory dict (O(1), zero DB latency)

**Complete method signatures:**

| Method | Parameters | Returns | Description |
|---|---|---|---|
| `load_from_db()` | — | None | SELECT all active pipelines from DB → populate in-memory dict |
| `register(config)` | `PipelineConfig` | None | UPSERT into PostgreSQL → update in-memory cache |
| `lookup(pipeline_id)` | `str` | `Optional[PipelineConfig]` | O(1) dict lookup — no DB query |
| `list_all()` | — | `List[PipelineConfig]` | Return all registered pipelines |
| `deactivate(pipeline_id)` | `str` | `bool` | Soft-delete: `is_active=FALSE` in DB, remove from memory |
| `get_cooldown_ttl(pipeline_id)` | `str` | `int` | Return per-pipeline TTL or global default |

**Per-pipeline cooldown TTL (v2):**
```python
def get_cooldown_ttl(self, pipeline_id: str) -> int:
    """Get the cooldown TTL for a specific pipeline.
    Returns the per-pipeline override if set, otherwise the global default.
    """
    config = self._registry.get(pipeline_id)
    if config and config.cooldown_ttl_override is not None:
        return config.cooldown_ttl_override
    return settings.cooldown_ttl_seconds
```

---

## 4.3 — Cooldown Manager

**File:** [cooldown.py](file:///c:/Github/Pulse/Pulse/backend/app/control/cooldown.py)

**Key format:** `cooldown:{pipeline_id}:{container_id}`

**CRITICAL:** Keys are scoped by BOTH `pipeline_id` AND `container_id`. Without this, a cooldown on Pipeline A's checkout service could suppress a legitimate action on Pipeline B's payments service.

**Complete method signatures:**

| Method | Parameters | Returns | Description |
|---|---|---|---|
| `connect()` | — | None | Initialize Redis connection |
| `disconnect()` | — | None | Close Redis connection |
| `is_cooling_down(pipeline_id, container_id)` | `str, str` | `bool` | `EXISTS` check on cooldown key |
| `set_cooldown(pipeline_id, container_id, ttl)` | `str, str, int` | None | `SETEX` key with TTL |
| `get_remaining_ttl(pipeline_id, container_id)` | `str, str` | `int` | `TTL` command; returns -1 if no cooldown |
| `clear_cooldown(pipeline_id, container_id)` | `str, str` | `bool` | `DEL` key (admin override) |
| `health_check()` | — | `bool` | `PING` command |

---

## 4.4 — Action Executor (with Input Sanitization)

**File:** [executor.py](file:///c:/Github/Pulse/Pulse/backend/app/control/executor.py)

**v2 Security Improvement:** Uses `subprocess.run()` with `shell=False` and list-based arguments to prevent command injection.

**Input validation rules:**
```python
import re

def _validate_container_id(self, container_id: str) -> bool:
    """Validate that container_id is a valid Docker container ID.
    Docker container IDs are 64-character hex strings.
    Short IDs are 12 characters.
    """
    return bool(re.match(r'^[a-f0-9]{12,64}$', container_id))

def _validate_pipeline_id(self, pipeline_id: str) -> bool:
    """Validate pipeline_id contains only safe characters.
    Allows: alphanumeric, dash, underscore, dot.
    """
    return bool(re.match(r'^[a-zA-Z0-9._-]+$', pipeline_id))
```

**Command building (shell=False):**
```python
def _build_command(self, action_type, container_id, config) -> list:
    """Build Docker CLI command as a list (not a string).
    Using list-based args with shell=False prevents injection.
    """
    if config.socket_path and config.host in ("localhost", "127.0.0.1"):
        host_flag = ["-H", f"unix://{config.socket_path}"]
    else:
        host_flag = ["-H", f"tcp://{config.host}:{config.port}"]

    if action_type == ActionType.RESTART:
        return ["docker"] + host_flag + ["restart", container_id]
    # ... other action types
```

---

## 4.5 — Control Loop Orchestrator

**File:** [loop.py](file:///c:/Github/Pulse/Pulse/backend/app/control/loop.py)

The central orchestration pipeline that runs on **every metric payload**:

```
Raw Metric (from Redis)
  → Store raw metric (TimescaleDB batch buffer)          [Stage 1]
  → Feature Engineering (Pandas rolling windows)         [Stage 2]
  → ML Prediction (Random Forest)                       [Stage 3]
  → Store processed features (TimescaleDB)               [Stage 4]
  → Broadcast to dashboard (WebSocket)                   [Stage 5]
  → If IMPENDING_CRASH with high confidence:             [Stage 6]
      → Check cooldown (Redis TTL)
      → Lookup pipeline context (Registry)
      → Execute remediation (subprocess)
      → Set cooldown (Redis TTL)
      → Log to audit trail (PostgreSQL)
      → Broadcast action event (WebSocket)
```

**Per-stage error isolation (v2):**
```python
async def process_metric(self, payload: MetricPayload) -> None:
    """Process a single metric through the entire pipeline.

    CRITICAL: Each stage is wrapped in its own try/except.
    A failure in storage should NOT prevent feature engineering.
    A failure in ML prediction should NOT prevent WebSocket broadcast.
    """
    # Stage 1: Store raw metric
    try:
        await timescale_writer.buffer_raw_metric(payload)
    except Exception as e:
        logger.error(f"[Stage 1] Storage failed: {e}")
        # Continue — storage failure shouldn't stop predictions

    # Stage 2: Feature engineering
    features = None
    try:
        features = feature_engine.ingest(payload)
    except Exception as e:
        logger.error(f"[Stage 2] Feature engineering failed: {e}")

    if features is None:
        # Still in warm-up or feature computation failed
        # Broadcast raw metric to dashboard anyway
        try:
            await ws_manager.broadcast_metric(payload)
        except Exception:
            pass
        return

    # Stage 3: ML prediction
    prediction = None
    try:
        prediction = classifier.predict(features)
    except Exception as e:
        logger.error(f"[Stage 3] ML prediction failed: {e}")

    # Stage 4: Store processed features
    if prediction:
        try:
            await timescale_writer.insert_processed_features(features, prediction)
        except Exception as e:
            logger.error(f"[Stage 4] Feature storage failed: {e}")

    # Stage 5: Broadcast to dashboard
    try:
        await ws_manager.broadcast_metric(payload)
        if prediction:
            await ws_manager.broadcast_prediction(prediction)
    except Exception as e:
        logger.error(f"[Stage 5] WebSocket broadcast failed: {e}")

    # Stage 6: Act on prediction
    if (prediction
        and prediction.state == PredictionState.IMPENDING_CRASH
        and prediction.confidence >= settings.prediction_confidence_threshold):
        try:
            await self._handle_impending_crash(prediction, features)
        except Exception as e:
            logger.error(f"[Stage 6] Remediation failed: {e}")
```

---

## Phase 4 — Verification Checklist

```bash
# Step 1: Create dummy model
cd c:\Github\Pulse\Pulse\backend
python -m scripts.create_dummy_model
# Expected: "Dummy model saved to app/ml/models/devops_rf_model.pkl"

# Step 2: Verify classifier loads
python -c "
from app.ml.classifier import classifier
classifier.load_model()
print(f'Model loaded: {classifier.is_loaded()}')
"

# Step 3: Test end-to-end prediction
python -c "
from app.ml.classifier import classifier
from app.api.schemas import FeatureVector
from datetime import datetime
classifier.load_model()
features = FeatureVector(
    pipeline_id='test', container_id='abc123', container_name='test-web',
    timestamp=datetime.utcnow(),
    cpu_1m_avg=85.0, cpu_5m_avg=82.0, mem_30s_delta=15.0,
    net_rx_1m_std=50000.0, cpu_mem_ratio=1.7,
    raw_cpu=90.0, raw_memory_mb=450.0
)
result = classifier.predict(features)
print(f'Prediction: {result.state_label} (confidence={result.confidence:.3f})')
"
```

---

# Phase 5: Real-Time Gateway & Application

**Objective:** Build the WebSocket connection manager, REST API routes, FastAPI application entry point with lifespan management, the Dockerfile, and the dummy model generator. After this phase, the complete Layer 2 Control Engine is fully functional end-to-end.

**Deliverables:**
- `backend/app/gateway/websocket.py` — WebSocket broadcast manager
- `backend/app/api/routes.py` — REST API endpoints
- `backend/app/main.py` — FastAPI application with lifespan
- `backend/Dockerfile` — Production Docker image
- `backend/scripts/create_dummy_model.py` — Placeholder ML model

**Dependencies:** All previous phases

**Estimated time:** 5-7 hours

---

## 5.1 — WebSocket Manager

**File:** [websocket.py](file:///c:/Github/Pulse/Pulse/backend/app/gateway/websocket.py)

**Message types pushed to clients:**
- `"metric"` — Raw metric data for live charts (every 3 seconds per container)
- `"prediction"` — ML prediction result (state + confidence)
- `"action"` — Remediation action event for action feed

**Key methods:**

| Method | Parameters | Returns | Description |
|---|---|---|---|
| `connect(ws)` | `WebSocket` | None | Accept connection, add to set |
| `disconnect(ws)` | `WebSocket` | None | Remove from set |
| `broadcast_metric(payload)` | `MetricPayload` | None | Push metric to all clients |
| `broadcast_prediction(pred)` | `PredictionResult` | None | Push prediction to all clients |
| `broadcast_action(action)` | `ActionEvent` | None | Push action event to all clients |
| `connection_count` | — | `int` | Property: number of active connections |

**Dead connection cleanup:**
The `_broadcast()` method silently removes clients that fail to receive messages (disconnected without proper close frame).

---

## 5.2 — REST API Routes

**File:** [routes.py](file:///c:/Github/Pulse/Pulse/backend/app/api/routes.py)

**Endpoint summary:**

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/health` | System health with component status |
| `GET` | `/api/pipelines` | List all registered pipelines |
| `POST` | `/api/pipelines` | Register a new pipeline |
| `DELETE` | `/api/pipelines/{id}` | Deactivate a pipeline |
| `GET` | `/api/metrics/{pipeline_id}/{container_id}` | Recent raw metrics (paginated) |
| `GET` | `/api/predictions` | Recent predictions (paginated) |
| `GET` | `/api/actions` | Recent actions (paginated, filterable) |
| `GET` | `/api/cooldown/{pipeline_id}/{container_id}` | Check cooldown status |
| `DELETE` | `/api/cooldown/{pipeline_id}/{container_id}` | Clear cooldown (admin) |
| `GET` | `/api/debug/feature-buffers` | Feature engine buffer levels |
| `GET` | `/api/debug/stats` | Internal statistics |

---

## 5.3 — FastAPI Main Application

**File:** [main.py](file:///c:/Github/Pulse/Pulse/backend/app/main.py)

**Lifespan startup order (order matters!):**

```
1. Connect to PostgreSQL/TimescaleDB        ← Database must be first
2. Start batch insert flush timer            ← Depends on database
3. Connect to Redis (for cooldowns)          ← Independent of database
4. Load Pipeline Registry from database      ← Depends on database
5. Load ML model from .pkl file              ← Independent
6. Connect Redis Subscriber                  ← Depends on Redis
7. Register control loop as metric callback  ← Depends on all above
8. Start subscriber listener (background)    ← Final step
```

**Lifespan shutdown order (reverse of startup):**

```
1. Cancel subscriber listener task
2. Stop batch insert flush timer (final flush)
3. Disconnect Redis subscriber
4. Disconnect cooldown manager
5. Disconnect database
```

---

## 5.4 — Dockerfile

**File:** [Dockerfile](file:///c:/Github/Pulse/Pulse/backend/Dockerfile)

```dockerfile
# ══════════════════════════════════════════════════════════════════
# Pulse Control Engine — Production Docker Image
# ══════════════════════════════════════════════════════════════════

FROM python:3.11-slim

# Install Docker CLI (needed for remediation commands)
RUN apt-get update && apt-get install -y --no-install-recommends \
    docker.io curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ app/
COPY scripts/ scripts/

# Expose API port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=20s \
    CMD curl -f http://localhost:8000/api/health || exit 1

# Run with Uvicorn (single worker — feature engine uses in-memory state)
CMD ["uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--log-level", "info", \
     "--access-log"]
```

---

## 5.5 — Dummy Model Generator

**File:** [create_dummy_model.py](file:///c:/Github/Pulse/Pulse/backend/scripts/create_dummy_model.py)

```python
"""
Creates a dummy Random Forest model for Layer 2 development.

This model produces structurally valid predictions with realistic
class distributions. It will be replaced by the real trained model
from Layer 3.

Usage:
    python -m scripts.create_dummy_model
"""
import numpy as np
from sklearn.ensemble import RandomForestClassifier
import joblib
from pathlib import Path

# Generate synthetic training data with realistic distributions
np.random.seed(42)
n_samples = 1000

# Simulate feature distributions
X = np.column_stack([
    np.random.normal(50, 20, n_samples),    # cpu_1m_avg (centered around 50%)
    np.random.normal(45, 18, n_samples),    # cpu_5m_avg (slightly lower)
    np.random.normal(0, 5, n_samples),      # mem_30s_delta (centered at 0, leaks are positive)
    np.random.normal(10000, 5000, n_samples),  # net_rx_1m_std
    np.random.normal(1.0, 0.5, n_samples),  # cpu_mem_ratio
])

# Realistic class distribution: 70% healthy, 20% transient, 10% crash
y = np.random.choice([0, 1, 2], n_samples, p=[0.7, 0.2, 0.1])

# Train model
model = RandomForestClassifier(
    n_estimators=100,
    max_depth=10,
    random_state=42,
    n_jobs=-1,
)
model.fit(X, y)

# Save
output_path = Path("app/ml/models/devops_rf_model.pkl")
output_path.parent.mkdir(parents=True, exist_ok=True)
joblib.dump(model, output_path)

print(f"✅ Dummy model saved to {output_path}")
print(f"   Feature names: [cpu_1m_avg, cpu_5m_avg, mem_30s_delta, net_rx_1m_std, cpu_mem_ratio]")
print(f"   Classes: {model.classes_}")
print(f"   Samples: {n_samples}, Estimators: 100, Max Depth: 10")
```

---

## Phase 5 — Final Verification Checklist

```bash
# ═══════════════════════════════════════════════════════════════════
# COMPLETE END-TO-END TEST SEQUENCE
# ═══════════════════════════════════════════════════════════════════

# ── 1. Build everything ──
cd c:\Github\Pulse\Pulse\infrastructure
docker compose build

# ── 2. Start the full stack ──
docker compose up -d

# ── 3. Verify all containers are healthy ──
docker compose ps
# Expected: redis(healthy), timescaledb(healthy), pulse-backend(healthy),
#           test-web(running), test-api(running), pulse-agent(healthy)

# ── 4. Generate dummy model ──
docker exec pulse-backend python -m scripts.create_dummy_model

# ── 5. Restart backend to pick up the model ──
docker compose restart pulse-backend

# ── 6. Check backend startup logs ──
docker compose logs pulse-backend --tail 30
# Expected: All 8 startup steps logged with ✅

# ── 7. Verify REST API ──
curl -s http://localhost:8000/api/health | python -m json.tool
# Expected: status=healthy, all components healthy

curl -s http://localhost:8000/api/pipelines | python -m json.tool
# Expected: dev-local pipeline listed

# ── 8. Test WebSocket ──
# Install wscat: npm install -g wscat
wscat -c ws://localhost:8000/ws
# Expected: receive JSON messages as metrics flow through

# ── 9. Wait for feature warm-up (36 seconds) ──
sleep 40

# ── 10. Verify data in database ──
docker exec pulse-timescaledb \
    psql -U pulse -d pulse_db -c "SELECT count(*) FROM raw_metrics;"
# Expected: rows accumulating

docker exec pulse-timescaledb \
    psql -U pulse -d pulse_db -c "SELECT count(*) FROM processed_features;"
# Expected: rows accumulating (after warm-up)

# ── 11. Verify REST API returns data ──
curl -s http://localhost:8000/api/debug/feature-buffers | python -m json.tool
curl -s http://localhost:8000/api/debug/stats | python -m json.tool

# ── 12. Test pipeline registration ──
curl -s -X POST http://localhost:8000/api/pipelines \
  -H "Content-Type: application/json" \
  -d '{"pipeline_id":"staging-checkout","display_name":"Staging Checkout","environment":"staging","host":"10.0.1.5"}'
# Expected: 201 with pipeline config

# ── 13. Verify graceful shutdown ──
docker compose stop pulse-backend
docker compose logs pulse-backend --tail 10
# Expected: "shutting down...", "shutdown complete"

# ── 14. Clean up ──
docker compose down -v
```

---

## Complete Data Flow Diagram

```mermaid
sequenceDiagram
    participant Agent as C++ Agent
    participant Redis as Redis Pub/Sub
    participant Sub as Redis Subscriber
    participant FE as Feature Engine
    participant ML as ML Classifier
    participant CL as Control Loop
    participant CD as Cooldown Manager
    participant REG as Pipeline Registry
    participant EXEC as Action Executor
    participant DB as TimescaleDB
    participant AUDIT as Audit Logger
    participant WS as WebSocket Gateway
    participant UI as React Dashboard

    Agent->>Redis: PUBLISH pulse:telemetry:{pipeline_id}
    Redis->>Sub: pmessage (pattern match)
    Sub->>CL: process_metric(payload)

    CL->>DB: buffer_raw_metric (batch)
    CL->>FE: ingest(payload)

    alt Warm-up (< 12 samples)
        FE-->>CL: None
        CL->>WS: broadcast_metric
        WS->>UI: {"type": "metric"}
    else Features ready
        FE-->>CL: FeatureVector
        CL->>ML: predict(features)
        ML-->>CL: PredictionResult
        CL->>DB: insert_processed_features
        CL->>WS: broadcast_metric + broadcast_prediction
        WS->>UI: {"type": "metric"} + {"type": "prediction"}

        alt State = IMPENDING_CRASH & confidence >= threshold
            CL->>CD: is_cooling_down?
            alt Cooldown Active
                CD-->>CL: True
                CL->>AUDIT: log_action(SUPPRESSED)
                CL->>WS: broadcast_action(SUPPRESSED)
            else No Cooldown
                CD-->>CL: False
                CL->>REG: lookup(pipeline_id)
                REG-->>CL: PipelineConfig
                CL->>EXEC: execute(RESTART, container_id, config)
                EXEC-->>CL: (success, message)
                CL->>CD: set_cooldown(TTL)
                CL->>AUDIT: log_action(SUCCESS/FAILED)
                CL->>WS: broadcast_action
                WS->>UI: {"type": "action"}
            end
        end
    end
```

---

## File Manifest — All 29 Files

| # | File Path | Phase | Type | Lines (est.) |
|---|---|---|---|---|
| 1 | `backend/requirements.txt` | 1 | Dependencies | 20 |
| 2 | `backend/.env.example` | 1 | Configuration | 30 |
| 3 | `backend/.dockerignore` | 1 | Build config | 10 |
| 4 | `backend/app/__init__.py` | 1 | Package | 0 |
| 5 | `backend/app/config.py` | 1 | Settings | 60 |
| 6 | `backend/app/api/__init__.py` | 1 | Package | 0 |
| 7 | `backend/app/api/schemas.py` | 1 | Pydantic models | 200 |
| 8 | `infrastructure/docker-compose.yml` | 1 | Infrastructure | +50 |
| 9 | `infrastructure/config/init.sql` | 1 | Database DDL | 100 |
| 10 | `backend/app/storage/__init__.py` | 2 | Package | 0 |
| 11 | `backend/app/storage/database.py` | 2 | SQLAlchemy | 80 |
| 12 | `backend/app/storage/timescale.py` | 2 | TimescaleDB writer | 280 |
| 13 | `backend/app/storage/audit.py` | 2 | Audit logger | 130 |
| 14 | `backend/app/ingestion/__init__.py` | 3 | Package | 0 |
| 15 | `backend/app/ingestion/subscriber.py` | 3 | Redis subscriber | 150 |
| 16 | `backend/app/ingestion/feature_engine.py` | 3 | Feature pipeline | 180 |
| 17 | `backend/app/ml/__init__.py` | 4 | Package | 0 |
| 18 | `backend/app/ml/classifier.py` | 4 | ML inference | 100 |
| 19 | `backend/app/control/__init__.py` | 4 | Package | 0 |
| 20 | `backend/app/control/registry.py` | 4 | Pipeline registry | 130 |
| 21 | `backend/app/control/cooldown.py` | 4 | Cooldown manager | 90 |
| 22 | `backend/app/control/executor.py` | 4 | Action executor | 120 |
| 23 | `backend/app/control/loop.py` | 4 | Control loop | 200 |
| 24 | `backend/app/gateway/__init__.py` | 5 | Package | 0 |
| 25 | `backend/app/gateway/websocket.py` | 5 | WebSocket manager | 120 |
| 26 | `backend/app/api/routes.py` | 5 | REST API | 180 |
| 27 | `backend/app/main.py` | 5 | FastAPI entry | 150 |
| 28 | `backend/Dockerfile` | 5 | Docker build | 25 |
| 29 | `backend/scripts/create_dummy_model.py` | 5 | Dev tooling | 40 |
| | | | **Total** | **~2,445** |

---

## Dependency Graph

```mermaid
graph TD
    subgraph "Phase 5 — Application"
        MAIN["main.py\n<i>FastAPI entry + lifespan</i>"]
        ROUTES["routes.py\n<i>REST API endpoints</i>"]
        WS["websocket.py\n<i>WebSocket broadcast</i>"]
        DOCKERFILE["Dockerfile\n<i>Production build</i>"]
        DUMMY["create_dummy_model.py\n<i>Placeholder ML model</i>"]
    end

    subgraph "Phase 4 — Intelligence"
        LOOP["loop.py\n<i>Control loop orchestrator</i>"]
        CLASSIFIER["classifier.py\n<i>Random Forest inference</i>"]
        REGISTRY["registry.py\n<i>Pipeline registry</i>"]
        COOLDOWN["cooldown.py\n<i>Redis TTL cooldown</i>"]
        EXECUTOR["executor.py\n<i>Docker command executor</i>"]
    end

    subgraph "Phase 3 — Ingestion"
        SUBSCRIBER["subscriber.py\n<i>Redis Pub/Sub fan-in</i>"]
        FEATURE["feature_engine.py\n<i>Pandas rolling features</i>"]
    end

    subgraph "Phase 2 — Storage"
        DATABASE["database.py\n<i>SQLAlchemy async engine</i>"]
        TIMESCALE["timescale.py\n<i>Batched metric writer</i>"]
        AUDIT["audit.py\n<i>Action audit logger</i>"]
    end

    subgraph "Phase 1 — Foundation"
        CONFIG["config.py\n<i>Pydantic Settings</i>"]
        SCHEMAS["schemas.py\n<i>All Pydantic models</i>"]
        SQL["init.sql\n<i>Database DDL</i>"]
        COMPOSE["docker-compose.yml\n<i>TimescaleDB + backend</i>"]
    end

    MAIN --> LOOP
    MAIN --> SUBSCRIBER
    MAIN --> CLASSIFIER
    MAIN --> REGISTRY
    MAIN --> COOLDOWN
    MAIN --> DATABASE
    MAIN --> TIMESCALE
    MAIN --> WS
    MAIN --> ROUTES

    LOOP --> FEATURE
    LOOP --> CLASSIFIER
    LOOP --> REGISTRY
    LOOP --> COOLDOWN
    LOOP --> EXECUTOR
    LOOP --> TIMESCALE
    LOOP --> AUDIT
    LOOP --> WS

    SUBSCRIBER --> CONFIG
    SUBSCRIBER --> SCHEMAS

    FEATURE --> SCHEMAS
    FEATURE --> CONFIG

    CLASSIFIER --> SCHEMAS
    CLASSIFIER --> CONFIG

    REGISTRY --> DATABASE
    REGISTRY --> SCHEMAS

    COOLDOWN --> CONFIG

    EXECUTOR --> SCHEMAS

    TIMESCALE --> DATABASE
    TIMESCALE --> SCHEMAS
    TIMESCALE --> CONFIG

    AUDIT --> DATABASE
    AUDIT --> SCHEMAS

    ROUTES --> REGISTRY
    ROUTES --> TIMESCALE
    ROUTES --> AUDIT
    ROUTES --> COOLDOWN
    ROUTES --> FEATURE

    DATABASE --> CONFIG
    COMPOSE --> SQL

    style MAIN fill:#e94560,stroke:#fff,color:#fff
    style LOOP fill:#cba6f7,stroke:#1e1e2e,color:#1e1e2e
    style CLASSIFIER fill:#cba6f7,stroke:#1e1e2e,color:#1e1e2e
    style SUBSCRIBER fill:#f9e2af,stroke:#1e1e2e,color:#1e1e2e
    style FEATURE fill:#f9e2af,stroke:#1e1e2e,color:#1e1e2e
    style DATABASE fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style TIMESCALE fill:#89b4fa,stroke:#1e1e2e,color:#1e1e2e
    style CONFIG fill:#a6e3a1,stroke:#1e1e2e,color:#1e1e2e
    style SCHEMAS fill:#a6e3a1,stroke:#1e1e2e,color:#1e1e2e
```

---

> [!TIP]
> **Implementation Order Matters:** Phase 1 creates the schema that Phase 2 writes to. Phase 2 provides storage that Phase 3 uses. Phase 3 produces feature vectors that Phase 4 classifies. Phase 5 ties everything together with the FastAPI application.

> [!IMPORTANT]
> **Key Success Metrics:**
> - Metric ingestion throughput: **≥ 100 messages/second** (Redis → Feature Engine → DB)
> - ML inference latency: **< 1 ms** per prediction (Random Forest on 5 features)
> - Batch insert efficiency: **10x fewer DB round-trips** vs individual inserts
> - WebSocket broadcast latency: **< 10 ms** to all connected clients
> - Feature warm-up time: **36 seconds** (12 samples × 3 seconds)
> - Cooldown check latency: **< 1 ms** (Redis EXISTS command)
> - API response time: **< 50 ms** for all REST endpoints
> - Memory footprint: **< 512 MB** for the entire backend container

> [!WARNING]
> **Single Worker Constraint:** The Feature Engine uses in-memory deque buffers keyed by `(pipeline_id, container_id)`. Running multiple Uvicorn workers would create independent buffer copies, breaking feature computation. Use `--workers 1` or migrate to Redis-backed feature buffers for horizontal scaling.
