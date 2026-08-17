# Layer 2 — The Control Engine (The Brain): Implementation Plan

> **Scope:** FastAPI backend, Redis subscriber, Feature Engineering, ML Inference, Pipeline Registry, Cooldown Store, Action Executor, Audit Logger, WebSocket Gateway, TimescaleDB/PostgreSQL storage, REST API
> **Target Directory:** `c:\Github\Pulse\Pulse\backend\`

---

## Background & Objective

Layer 2 is the central nervous system of Pulse. It is a **single shared instance** that serves the entire fleet. It receives raw telemetry from all C++ agents (via Redis Pub/Sub), engineers predictive features, invokes the ML classifier, and — when danger is detected — executes targeted remediation against the correct pipeline while broadcasting live state to all connected dashboard clients.

**This layer contains 7 sub-components:**

| Sub-Component | Technology | Responsibility |
|---|---|---|
| **Ingestion API** | FastAPI (Python) | Subscribes to Redis, receives tagged metric streams from all pipelines |
| **Feature Engineering** | Pandas, NumPy | Computes rolling averages, rates of change, volatility — scoped per `(pipeline_id, container_id)` |
| **ML Inference** | Scikit-learn (joblib) | Loads serialized `.pkl` model, runs prediction on feature vectors |
| **Pipeline Registry** | In-memory dict + PostgreSQL | Maps `pipeline_id` → `{host, socket_path, credentials, docker_context}` |
| **Cooldown Store** | Redis TTL keys | Anti-thrashing: key `cooldown:{pipeline_id}:{container_id}` with configurable TTL |
| **Action Executor** | Python `subprocess` | Fires Docker commands against the correct pipeline's execution context |
| **Audit Logger** | PostgreSQL | Logs every autonomous action with timestamp, pipeline, container, action, confidence |

---

## User Review Required

> [!IMPORTANT]
> **PostgreSQL + TimescaleDB:** The plan provisions TimescaleDB as a Docker container (`timescale/timescaledb:latest-pg16`). This is a PostgreSQL extension — we use a single PostgreSQL instance with TimescaleDB enabled for both time-series metrics AND the audit log / pipeline registry tables. Confirm if this is acceptable or if you'd prefer separate PostgreSQL instances.

> [!IMPORTANT]
> **ML Model File:** Layer 2 expects a trained `.pkl` model file at `backend/app/ml/models/devops_rf_model.pkl`. Since Layer 3 (ML Training Pipeline) hasn't been built yet, this plan includes a **placeholder dummy model** that outputs random predictions. It will be swapped for the real model when Layer 3 is complete.

> [!WARNING]
> **Docker Socket Access for Remediation:** The Action Executor runs `docker restart` / `docker service scale` commands via Python `subprocess`. The backend container will need the Docker socket mounted (`/var/run/docker.sock`) to execute these commands. This is a deliberate security trade-off for autonomous self-healing.

---

## Open Questions

> [!IMPORTANT]
> **Q1:** The cooldown TTL is specified as 300 seconds (5 minutes) in the architecture. Should this be configurable per-pipeline, or a single global value set via environment variable?

> [!IMPORTANT]
> **Q2:** For the REST API, should we implement authentication (e.g., API key header) for pipeline registration endpoints, or leave them open for now during development?

> [!IMPORTANT]
> **Q3:** The architecture mentions the FastAPI workers scale via Uvicorn process pool. For initial development, should we run a single worker or configure multiple workers (`--workers 4`)?

> [!IMPORTANT]
> **Q4:** TimescaleDB chunk interval — the default is 7 days. For a 3-second polling interval generating high-volume data, should we use a shorter chunk interval (e.g., 1 day) for better query performance?

---

## Proposed Changes

This plan is broken into **8 phases**, building from foundational infrastructure up to the complete orchestrated system.

---

### Phase 1: Python Project Scaffolding

Set up the Python project structure, virtual environment, and all dependencies.

---

#### [NEW] [requirements.txt](file:///c:/Github/Pulse/Pulse/backend/requirements.txt)

All dependencies pinned to exact versions for reproducibility:

```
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

| Package | Purpose |
|---|---|
| `fastapi` | Async web framework — REST API + WebSocket server |
| `uvicorn[standard]` | ASGI server with lifespan support |
| `pydantic` / `pydantic-settings` | Data validation for metric payloads + env-based configuration |
| `redis[hiredis]` | Async Redis client with C-extension parser for Pub/Sub + cooldown TTL |
| `sqlalchemy[asyncio]` + `asyncpg` | Async ORM for PostgreSQL/TimescaleDB operations |
| `psycopg2-binary` | Synchronous PostgreSQL driver (used for DDL setup scripts) |
| `pandas` + `numpy` | Rolling-window feature engineering on time-series metric data |
| `scikit-learn` + `joblib` | ML model loading (`joblib.load()`) and inference (`predict_proba()`) |
| `websockets` | WebSocket protocol support for FastAPI |
| `orjson` | High-performance JSON serialization (3-10x faster than stdlib `json`) |
| `python-dotenv` | Load `.env` files during local development |

---

#### [NEW] Directory skeleton

Create the complete directory tree with `__init__.py` files:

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

#### [NEW] [.env.example](file:///c:/Github/Pulse/Pulse/backend/.env.example)

Template for all environment variables:

```env
# ── Redis ──
REDIS_HOST=localhost
REDIS_PORT=6379
REDIS_DB=0

# ── PostgreSQL / TimescaleDB ──
DATABASE_URL=postgresql+asyncpg://pulse:pulse_secret@localhost:5432/pulse_db
DATABASE_URL_SYNC=postgresql://pulse:pulse_secret@localhost:5432/pulse_db

# ── ML Model ──
MODEL_PATH=app/ml/models/devops_rf_model.pkl

# ── Control Loop ──
COOLDOWN_TTL_SECONDS=300
PREDICTION_CONFIDENCE_THRESHOLD=0.7

# ── Server ──
HOST=0.0.0.0
PORT=8000
LOG_LEVEL=info
CORS_ORIGINS=["http://localhost:3000"]

# ── Feature Engineering ──
POLL_INTERVAL_SEC=3
FEATURE_WARMUP_SAMPLES=12
```

---

#### [NEW] [.dockerignore](file:///c:/Github/Pulse/Pulse/backend/.dockerignore)

```
__pycache__
*.pyc
.env
.venv
.git
*.md
tests/
```

---

### Phase 2: Docker Infrastructure — PostgreSQL + TimescaleDB

Provision the database containers and initialize the schema.

---

#### [MODIFY] [docker-compose.yml](file:///c:/Github/Pulse/Pulse/infrastructure/docker-compose.yml)

Add the following services to the existing Layer 1 docker-compose file:

```yaml
  # ── TimescaleDB (PostgreSQL + Time-Series Extension) ──
  timescaledb:
    image: timescale/timescaledb:latest-pg16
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
    networks: [pulse-net]

  # ── Pulse Backend (FastAPI) ──
  pulse-backend:
    build: ../backend
    environment:
      - REDIS_HOST=redis
      - REDIS_PORT=6379
      - DATABASE_URL=postgresql+asyncpg://pulse:pulse_secret@timescaledb:5432/pulse_db
      - DATABASE_URL_SYNC=postgresql://pulse:pulse_secret@timescaledb:5432/pulse_db
      - MODEL_PATH=app/ml/models/devops_rf_model.pkl
      - COOLDOWN_TTL_SECONDS=300
      - HOST=0.0.0.0
      - PORT=8000
      - LOG_LEVEL=info
    ports:
      - "8000:8000"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
    depends_on:
      redis: { condition: service_healthy }
      timescaledb: { condition: service_healthy }
    networks: [pulse-net]

volumes:
  timescaledb_data:
```

---

#### [NEW] [init.sql](file:///c:/Github/Pulse/Pulse/infrastructure/config/init.sql)

Database initialization script — runs automatically on first container start:

```sql
-- ============================================================
-- Pulse Database Schema — PostgreSQL + TimescaleDB
-- ============================================================

-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- ────────────────────────────────────────────────────────────
-- TABLE 1: raw_metrics
-- Stores every 3-second metric payload from all agents
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS raw_metrics (
    id              BIGSERIAL,
    time            TIMESTAMPTZ     NOT NULL,
    pipeline_id     TEXT            NOT NULL,
    container_id    TEXT            NOT NULL,
    container_name  TEXT            NOT NULL,
    cpu_usage_pct   DOUBLE PRECISION,
    memory_usage_mb DOUBLE PRECISION,
    memory_limit_mb DOUBLE PRECISION,
    disk_read_bytes BIGINT,
    disk_write_bytes BIGINT,
    network_rx_bytes BIGINT,
    network_tx_bytes BIGINT,
    tcp_connections INTEGER,
    packet_drops    INTEGER
);

-- Convert to TimescaleDB hypertable (time-partitioned)
SELECT create_hypertable('raw_metrics', 'time',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists => TRUE
);

-- Index for fast lookups by pipeline + container
CREATE INDEX IF NOT EXISTS idx_raw_metrics_pipeline_container
    ON raw_metrics (pipeline_id, container_id, time DESC);

-- ────────────────────────────────────────────────────────────
-- TABLE 2: processed_features
-- Stores engineered features after Pandas rolling window
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS processed_features (
    id              BIGSERIAL,
    time            TIMESTAMPTZ     NOT NULL,
    pipeline_id     TEXT            NOT NULL,
    container_id    TEXT            NOT NULL,
    container_name  TEXT            NOT NULL,
    cpu_1m_avg      DOUBLE PRECISION,
    cpu_5m_avg      DOUBLE PRECISION,
    mem_30s_delta   DOUBLE PRECISION,
    net_rx_1m_std   DOUBLE PRECISION,
    cpu_mem_ratio   DOUBLE PRECISION,
    prediction      INTEGER,        -- 0=healthy, 1=transient, 2=at-risk
    confidence      DOUBLE PRECISION,
    raw_cpu         DOUBLE PRECISION,
    raw_memory_mb   DOUBLE PRECISION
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
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS action_log (
    id              BIGSERIAL       PRIMARY KEY,
    time            TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    pipeline_id     TEXT            NOT NULL,
    container_id    TEXT            NOT NULL,
    container_name  TEXT            NOT NULL,
    action_type     TEXT            NOT NULL,   -- 'restart', 'scale_up', 'scale_down'
    confidence      DOUBLE PRECISION NOT NULL,
    prediction_state INTEGER       NOT NULL,    -- should always be 2
    features_snapshot JSONB,                     -- the feature vector that triggered this
    result          TEXT,                        -- 'success', 'failed', 'suppressed'
    error_message   TEXT,                        -- error details if failed
    cooldown_set    BOOLEAN         DEFAULT TRUE,
    cooldown_ttl_sec INTEGER       DEFAULT 300
);

CREATE INDEX IF NOT EXISTS idx_action_log_pipeline_time
    ON action_log (pipeline_id, time DESC);

CREATE INDEX IF NOT EXISTS idx_action_log_result
    ON action_log (result, time DESC);

-- ────────────────────────────────────────────────────────────
-- TABLE 4: pipeline_registry
-- Maps pipeline_id → execution context for remediation routing
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pipeline_registry (
    pipeline_id     TEXT            PRIMARY KEY,
    display_name    TEXT            NOT NULL,
    environment     TEXT            NOT NULL DEFAULT 'production',
    host            TEXT            NOT NULL,
    port            INTEGER         DEFAULT 2375,
    socket_path     TEXT            DEFAULT '/var/run/docker.sock',
    docker_context  TEXT,
    credentials     JSONB,          -- encrypted in future scope
    is_active       BOOLEAN         DEFAULT TRUE,
    created_at      TIMESTAMPTZ     DEFAULT NOW(),
    updated_at      TIMESTAMPTZ     DEFAULT NOW()
);

-- ────────────────────────────────────────────────────────────
-- Insert a default development pipeline
-- ────────────────────────────────────────────────────────────
INSERT INTO pipeline_registry (pipeline_id, display_name, environment, host, socket_path)
VALUES ('dev-local', 'Local Development', 'development', 'localhost', '/var/run/docker.sock')
ON CONFLICT (pipeline_id) DO NOTHING;
```

---

### Phase 3: Pydantic Data Models & Application Configuration

Define all data transfer objects and the centralized configuration system.

---

#### [NEW] [config.py](file:///c:/Github/Pulse/Pulse/backend/app/config.py)

Centralized configuration using `pydantic-settings` — reads from environment variables with sensible defaults:

```python
from pydantic_settings import BaseSettings
from typing import List

class Settings(BaseSettings):
    """Application-wide configuration. All values can be overridden via env vars."""

    # ── Redis ──
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0

    # ── Database ──
    database_url: str = "postgresql+asyncpg://pulse:pulse_secret@localhost:5432/pulse_db"
    database_url_sync: str = "postgresql://pulse:pulse_secret@localhost:5432/pulse_db"

    # ── ML Model ──
    model_path: str = "app/ml/models/devops_rf_model.pkl"
    prediction_confidence_threshold: float = 0.7

    # ── Control Loop ──
    cooldown_ttl_seconds: int = 300

    # ── Server ──
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "info"
    cors_origins: List[str] = ["http://localhost:3000"]

    # ── Feature Engineering ──
    poll_interval_sec: int = 3
    feature_warmup_samples: int = 12  # minimum samples before prediction

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()
```

**Usage everywhere:** `from app.config import settings`

---

#### [NEW] [schemas.py](file:///c:/Github/Pulse/Pulse/backend/app/api/schemas.py)

All Pydantic models for API request/response validation and internal data transfer:

```python
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime
from enum import IntEnum

# ── Enums ──

class PredictionState(IntEnum):
    """ML classifier output states"""
    HEALTHY = 0
    TRANSIENT_SPIKE = 1
    IMPENDING_CRASH = 2

class ActionType(str, Enum):
    """Types of remediation actions"""
    RESTART = "restart"
    SCALE_UP = "scale_up"
    SCALE_DOWN = "scale_down"

class ActionResult(str, Enum):
    """Outcome of a remediation action"""
    SUCCESS = "success"
    FAILED = "failed"
    SUPPRESSED = "suppressed"

# ── Metric Payload (from C++ Agent via Redis) ──

class MetricData(BaseModel):
    """Inner metrics object matching the agent's JSON schema"""
    cpu_usage_pct: float
    memory_usage_mb: float
    memory_limit_mb: float
    disk_read_bytes: int
    disk_write_bytes: int
    network_rx_bytes: int
    network_tx_bytes: int
    tcp_connections: int
    packet_drops: int

class MetricPayload(BaseModel):
    """Complete metric payload as published by the C++ agent"""
    pipeline_id: str
    container_id: str
    container_name: str
    timestamp: datetime
    metrics: MetricData

# ── Feature Vector (output of Feature Engineering) ──

class FeatureVector(BaseModel):
    """Engineered features fed to the ML model"""
    pipeline_id: str
    container_id: str
    container_name: str
    timestamp: datetime
    cpu_1m_avg: float
    cpu_5m_avg: float
    mem_30s_delta: float
    net_rx_1m_std: float
    cpu_mem_ratio: float
    raw_cpu: float          # pass-through for dashboard display
    raw_memory_mb: float    # pass-through for dashboard display

# ── Prediction Result ──

class PredictionResult(BaseModel):
    """Output of the ML classifier"""
    pipeline_id: str
    container_id: str
    container_name: str
    timestamp: datetime
    state: PredictionState
    confidence: float = Field(ge=0.0, le=1.0)
    features: FeatureVector
    state_label: str  # "HEALTHY", "TRANSIENT_SPIKE", "IMPENDING_CRASH"

# ── Action Event (for audit log + WebSocket push) ──

class ActionEvent(BaseModel):
    """Record of an autonomous remediation action"""
    pipeline_id: str
    container_id: str
    container_name: str
    timestamp: datetime
    action_type: ActionType
    confidence: float
    prediction_state: PredictionState
    features_snapshot: Dict[str, Any]
    result: ActionResult
    error_message: Optional[str] = None
    cooldown_set: bool = True
    cooldown_ttl_sec: int = 300

# ── Pipeline Registry ──

class PipelineConfig(BaseModel):
    """Execution context for a monitored pipeline"""
    pipeline_id: str
    display_name: str
    environment: str = "production"  # production, staging, development
    host: str
    port: int = 2375
    socket_path: str = "/var/run/docker.sock"
    docker_context: Optional[str] = None
    credentials: Optional[Dict[str, str]] = None
    is_active: bool = True

class PipelineCreateRequest(BaseModel):
    """Request body for POST /api/pipelines"""
    id: str = Field(..., alias="pipeline_id")
    display_name: str
    environment: str = "production"
    host: str
    port: int = 2375
    socket_path: str = "/var/run/docker.sock"
    docker_context: Optional[str] = None

class PipelineListResponse(BaseModel):
    """Response for GET /api/pipelines"""
    pipelines: List[PipelineConfig]
    total: int

# ── WebSocket Messages ──

class WSMessage(BaseModel):
    """Envelope for all WebSocket pushes"""
    type: str       # "metric", "prediction", "action"
    data: Dict[str, Any]
    timestamp: datetime
```

---

### Phase 4: Database Layer — SQLAlchemy Async + TimescaleDB

Set up the async database engine and all storage operations.

---

#### [NEW] [database.py](file:///c:/Github/Pulse/Pulse/backend/app/storage/database.py)

Core database connection management:

```python
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from app.config import settings

class Database:
    """Manages the async SQLAlchemy engine and session factory."""

    def __init__(self):
        self.engine = None
        self.session_factory = None

    async def connect(self):
        """Initialize the async database engine.
        Called once during FastAPI lifespan startup."""
        self.engine = create_async_engine(
            settings.database_url,
            pool_size=20,           # max concurrent connections
            max_overflow=10,        # extra connections under burst
            pool_timeout=30,        # seconds to wait for a connection
            pool_recycle=3600,      # recycle connections after 1 hour
            echo=False,             # set True for SQL debug logging
        )
        self.session_factory = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    async def disconnect(self):
        """Dispose of all connections.
        Called during FastAPI lifespan shutdown."""
        if self.engine:
            await self.engine.dispose()

    def get_session(self) -> AsyncSession:
        """Get a new async session for database operations."""
        return self.session_factory()

# Singleton instance
db = Database()
```

**Key design decisions:**
- `pool_size=20`: Supports high-throughput metric inserts (every 3 seconds × N containers)
- `pool_recycle=3600`: Prevents stale PostgreSQL connections
- `async_sessionmaker`: All DB operations are non-blocking — the event loop is never blocked by I/O

---

#### [NEW] [timescale.py](file:///c:/Github/Pulse/Pulse/backend/app/storage/timescale.py)

TimescaleDB metric writer — handles both raw metrics and processed features:

```python
from datetime import datetime
from sqlalchemy import text
from app.storage.database import db
from app.api.schemas import MetricPayload, FeatureVector, PredictionResult
import logging

logger = logging.getLogger("pulse.storage.timescale")

class TimescaleWriter:
    """Writes metric data to TimescaleDB hypertables."""

    async def insert_raw_metric(self, payload: MetricPayload) -> None:
        """Insert a raw 3-second metric payload from a C++ agent.

        Args:
            payload: Validated MetricPayload from Redis subscriber
        """
        query = text("""
            INSERT INTO raw_metrics
                (time, pipeline_id, container_id, container_name,
                 cpu_usage_pct, memory_usage_mb, memory_limit_mb,
                 disk_read_bytes, disk_write_bytes,
                 network_rx_bytes, network_tx_bytes,
                 tcp_connections, packet_drops)
            VALUES
                (:time, :pipeline_id, :container_id, :container_name,
                 :cpu, :mem, :mem_limit,
                 :disk_r, :disk_w,
                 :net_rx, :net_tx,
                 :tcp, :drops)
        """)
        async with db.get_session() as session:
            await session.execute(query, {
                "time": payload.timestamp,
                "pipeline_id": payload.pipeline_id,
                "container_id": payload.container_id,
                "container_name": payload.container_name,
                "cpu": payload.metrics.cpu_usage_pct,
                "mem": payload.metrics.memory_usage_mb,
                "mem_limit": payload.metrics.memory_limit_mb,
                "disk_r": payload.metrics.disk_read_bytes,
                "disk_w": payload.metrics.disk_write_bytes,
                "net_rx": payload.metrics.network_rx_bytes,
                "net_tx": payload.metrics.network_tx_bytes,
                "tcp": payload.metrics.tcp_connections,
                "drops": payload.metrics.packet_drops,
            })
            await session.commit()

    async def insert_processed_features(
        self, features: FeatureVector, prediction: PredictionResult
    ) -> None:
        """Insert engineered features + prediction result.

        Args:
            features: The 5-feature vector from the feature engine
            prediction: The ML model's classification output
        """
        query = text("""
            INSERT INTO processed_features
                (time, pipeline_id, container_id, container_name,
                 cpu_1m_avg, cpu_5m_avg, mem_30s_delta,
                 net_rx_1m_std, cpu_mem_ratio,
                 prediction, confidence,
                 raw_cpu, raw_memory_mb)
            VALUES
                (:time, :pipeline_id, :container_id, :container_name,
                 :cpu_1m, :cpu_5m, :mem_delta,
                 :net_std, :cpu_mem,
                 :pred, :conf,
                 :raw_cpu, :raw_mem)
        """)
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
            })
            await session.commit()

    async def query_recent_metrics(
        self, pipeline_id: str, container_id: str, limit: int = 100
    ) -> list:
        """Query recent raw metrics for a specific container.
        Used by the REST API for dashboard history requests."""
        query = text("""
            SELECT * FROM raw_metrics
            WHERE pipeline_id = :pipeline_id
              AND container_id = :container_id
            ORDER BY time DESC
            LIMIT :limit
        """)
        async with db.get_session() as session:
            result = await session.execute(query, {
                "pipeline_id": pipeline_id,
                "container_id": container_id,
                "limit": limit,
            })
            return [dict(row._mapping) for row in result]

# Singleton instance
timescale_writer = TimescaleWriter()
```

---

#### [NEW] [audit.py](file:///c:/Github/Pulse/Pulse/backend/app/storage/audit.py)

PostgreSQL audit logger — records every autonomous remediation action:

```python
from sqlalchemy import text
from app.storage.database import db
from app.api.schemas import ActionEvent
import orjson
import logging

logger = logging.getLogger("pulse.storage.audit")

class AuditLogger:
    """Writes action events to the PostgreSQL audit log.
    
    Every autonomous remediation action is permanently recorded
    with full context for compliance and debugging.
    """

    async def log_action(self, event: ActionEvent) -> int:
        """Insert an action event into the audit log.

        Args:
            event: The complete action event record

        Returns:
            The auto-generated action_log.id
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
        async with db.get_session() as session:
            result = await session.execute(query, {
                "time": event.timestamp,
                "pipeline_id": event.pipeline_id,
                "container_id": event.container_id,
                "container_name": event.container_name,
                "action_type": event.action_type,
                "confidence": event.confidence,
                "prediction_state": event.prediction_state,
                "features": orjson.dumps(event.features_snapshot).decode(),
                "result": event.result,
                "error_msg": event.error_message,
                "cooldown_set": event.cooldown_set,
                "cooldown_ttl": event.cooldown_ttl_sec,
            })
            await session.commit()
            row = result.fetchone()
            action_id = row[0]
            logger.info(
                f"Audit logged: action_id={action_id} "
                f"pipeline={event.pipeline_id} "
                f"container={event.container_id} "
                f"action={event.action_type} "
                f"result={event.result}"
            )
            return action_id

    async def get_recent_actions(
        self, pipeline_id: str = None, limit: int = 50
    ) -> list:
        """Query recent actions, optionally filtered by pipeline.
        Used by the REST API and dashboard action feed."""
        if pipeline_id:
            query = text("""
                SELECT * FROM action_log
                WHERE pipeline_id = :pipeline_id
                ORDER BY time DESC LIMIT :limit
            """)
            params = {"pipeline_id": pipeline_id, "limit": limit}
        else:
            query = text("""
                SELECT * FROM action_log
                ORDER BY time DESC LIMIT :limit
            """)
            params = {"limit": limit}

        async with db.get_session() as session:
            result = await session.execute(query, params)
            return [dict(row._mapping) for row in result]

# Singleton instance
audit_logger = AuditLogger()
```

---

### Phase 5: Redis Subscriber — Fan-In Listener

The async listener that subscribes to all telemetry channels from all agents.

---

#### [NEW] [subscriber.py](file:///c:/Github/Pulse/Pulse/backend/app/ingestion/subscriber.py)

```python
import asyncio
import redis.asyncio as aioredis
import orjson
import logging
from typing import Callable, Awaitable
from app.config import settings
from app.api.schemas import MetricPayload
from datetime import datetime

logger = logging.getLogger("pulse.ingestion.subscriber")

class RedisSubscriber:
    """Subscribes to all pulse:telemetry:* channels via Redis Pub/Sub.

    Acts as the fan-in listener, receiving tagged metric streams
    from all C++ telemetry agents across the fleet.
    """

    def __init__(self):
        self.redis: aioredis.Redis = None
        self.pubsub: aioredis.client.PubSub = None
        self._running: bool = False
        self._on_metric: Callable[[MetricPayload], Awaitable[None]] = None

    async def connect(self) -> None:
        """Establish Redis connection and subscribe to telemetry pattern.

        Subscribes to pattern: pulse:telemetry:*
        This matches ALL pipeline channels:
          - pulse:telemetry:prod-payments
          - pulse:telemetry:staging-checkout
          - pulse:telemetry:dev-local
          - etc.
        """
        self.redis = aioredis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            decode_responses=True,      # auto-decode bytes → str
            socket_keepalive=True,
            socket_connect_timeout=5,
            retry_on_timeout=True,
        )
        self.pubsub = self.redis.pubsub()
        await self.pubsub.psubscribe("pulse:telemetry:*")
        logger.info("Subscribed to pattern: pulse:telemetry:*")

    async def disconnect(self) -> None:
        """Clean shutdown of Redis Pub/Sub connection."""
        self._running = False
        if self.pubsub:
            await self.pubsub.punsubscribe("pulse:telemetry:*")
            await self.pubsub.close()
        if self.redis:
            await self.redis.close()
        logger.info("Redis subscriber disconnected")

    def on_metric(self, callback: Callable[[MetricPayload], Awaitable[None]]) -> None:
        """Register the callback that processes each incoming metric.

        Args:
            callback: Async function that receives a validated MetricPayload.
                      This is the entry point into the feature engineering pipeline.
        """
        self._on_metric = callback

    async def listen(self) -> None:
        """Main listener loop. Runs indefinitely as a background asyncio task.

        For each message received:
        1. Validate it is a 'pmessage' (pattern-matched message)
        2. Parse JSON payload using orjson (fast)
        3. Validate against MetricPayload Pydantic model
        4. Dispatch to the registered callback

        On parse/validation errors: log warning and skip (don't crash the loop).
        On Redis connection loss: attempt reconnection with exponential backoff.
        """
        self._running = True
        retry_delay = 1  # seconds

        while self._running:
            try:
                async for message in self.pubsub.listen():
                    if not self._running:
                        break

                    # Only process pattern-matched messages
                    if message["type"] != "pmessage":
                        continue

                    try:
                        # Parse and validate
                        raw_data = orjson.loads(message["data"])
                        payload = MetricPayload(**raw_data)

                        # Dispatch to feature engine
                        if self._on_metric:
                            await self._on_metric(payload)

                    except orjson.JSONDecodeError as e:
                        logger.warning(f"Invalid JSON from channel "
                                       f"{message.get('channel')}: {e}")
                    except Exception as e:
                        logger.warning(f"Failed to process metric: {e}")

                # Reset retry delay on successful loop
                retry_delay = 1

            except aioredis.ConnectionError as e:
                logger.error(f"Redis connection lost: {e}. "
                             f"Retrying in {retry_delay}s...")
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 30)  # exponential backoff, max 30s
                try:
                    await self.connect()
                except Exception:
                    pass  # will retry on next loop iteration

            except asyncio.CancelledError:
                logger.info("Subscriber listen loop cancelled")
                break

            except Exception as e:
                logger.exception(f"Unexpected error in subscriber: {e}")
                await asyncio.sleep(retry_delay)

# Singleton instance
redis_subscriber = RedisSubscriber()
```

**Key design decisions:**
- **Pattern subscription** (`psubscribe("pulse:telemetry:*")`) — automatically captures metrics from any new pipeline without reconfiguration
- **`orjson`** for parsing — 3-10x faster than stdlib `json`, critical at high message volumes
- **Exponential backoff** on reconnection — prevents thundering herd on Redis restart
- **Error isolation** — a malformed message from one agent never crashes the entire subscriber loop

---

### Phase 6: Feature Engineering Pipeline

The Pandas-based rolling window computation engine — the most data-intensive component.

---

#### [NEW] [feature_engine.py](file:///c:/Github/Pulse/Pulse/backend/app/ingestion/feature_engine.py)

```python
import pandas as pd
import numpy as np
from collections import defaultdict, deque
from typing import Optional, Dict, Tuple
from datetime import datetime
import logging
from app.api.schemas import MetricPayload, FeatureVector
from app.config import settings

logger = logging.getLogger("pulse.ingestion.feature_engine")

# Type alias for the composite isolation key
IsolationKey = Tuple[str, str]  # (pipeline_id, container_id)

class FeatureEngine:
    """Computes rolling-window features from raw telemetry metrics.

    CRITICAL DESIGN: All features are computed per (pipeline_id, container_id) pair.
    Feature state from Pipeline A's web server NEVER contaminates Pipeline B's
    database container.

    Uses deque-based ring buffers (not full DataFrames) for memory efficiency
    at scale — each buffer holds at most MAX_BUFFER_SIZE samples.
    """

    # ── Buffer Configuration ──
    MAX_BUFFER_SIZE = 120           # 120 samples × 3 sec = 6 minutes of history
    WINDOW_1M = 20                  # 20 samples × 3 sec = 1 minute
    WINDOW_5M = 100                 # 100 samples × 3 sec = 5 minutes
    WINDOW_30S = 10                 # 10 samples × 3 sec = 30 seconds
    MIN_SAMPLES = 12                # minimum samples before computing features

    def __init__(self):
        # Isolated ring buffers: one per (pipeline_id, container_id)
        self._buffers: Dict[IsolationKey, deque] = defaultdict(
            lambda: deque(maxlen=self.MAX_BUFFER_SIZE)
        )
        # Track container names for each key
        self._container_names: Dict[IsolationKey, str] = {}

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
            "network_rx_bytes": payload.metrics.network_rx_bytes,
        })

        buffer = self._buffers[key]

        # Warm-up check: need at least MIN_SAMPLES for rolling windows
        if len(buffer) < self.MIN_SAMPLES:
            logger.debug(
                f"Warm-up: {key} has {len(buffer)}/{self.MIN_SAMPLES} samples"
            )
            return None

        # Convert deque to DataFrame for Pandas rolling computations
        df = pd.DataFrame(list(buffer))

        # ── Feature 1: cpu_1m_avg ──
        # Rolling mean of cpu_usage_pct over 1-minute window (20 samples)
        # Purpose: Smooths short-term CPU noise
        window_1m = min(self.WINDOW_1M, len(df))
        cpu_1m_avg = df["cpu_usage_pct"].rolling(window=window_1m).mean().iloc[-1]

        # ── Feature 2: cpu_5m_avg ──
        # Rolling mean of cpu_usage_pct over 5-minute window (100 samples)
        # Purpose: Captures sustained load trends
        window_5m = min(self.WINDOW_5M, len(df))
        cpu_5m_avg = df["cpu_usage_pct"].rolling(window=window_5m).mean().iloc[-1]

        # ── Feature 3: mem_30s_delta ──
        # Difference in memory over 30-second window (10 samples)
        # Purpose: Detects memory leaks (monotonic rise)
        window_30s = min(self.WINDOW_30S, len(df))
        mem_30s_delta = (
            df["memory_usage_mb"].iloc[-1] -
            df["memory_usage_mb"].iloc[-window_30s]
        )

        # ── Feature 4: net_rx_1m_std ──
        # Rolling standard deviation of network_rx_bytes over 1-minute window
        # Purpose: Detects traffic spike volatility
        net_rx_1m_std = (
            df["network_rx_bytes"]
            .rolling(window=window_1m)
            .std()
            .iloc[-1]
        )
        # Handle NaN for first window
        if pd.isna(net_rx_1m_std):
            net_rx_1m_std = 0.0

        # ── Feature 5: cpu_mem_ratio ──
        # Instantaneous ratio: cpu_usage_pct / memory_usage_pct
        # Purpose: Identifies resource imbalance
        memory_pct = (
            payload.metrics.memory_usage_mb / payload.metrics.memory_limit_mb * 100.0
            if payload.metrics.memory_limit_mb > 0
            else 0.0
        )
        cpu_mem_ratio = (
            payload.metrics.cpu_usage_pct / memory_pct
            if memory_pct > 0
            else 0.0
        )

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
        )

    def get_buffer_status(self) -> Dict[str, int]:
        """Return the current buffer sizes for all tracked containers.
        Useful for debugging and health monitoring."""
        return {
            f"{pid}:{cid}": len(buf)
            for (pid, cid), buf in self._buffers.items()
        }

    def clear(self, key: IsolationKey = None) -> None:
        """Clear buffer(s). If key is None, clear all buffers."""
        if key:
            self._buffers.pop(key, None)
        else:
            self._buffers.clear()
            self._container_names.clear()

# Singleton instance
feature_engine = FeatureEngine()
```

**Key design decisions:**
- **`deque(maxlen=120)`** ring buffer — automatically evicts old samples, bounded memory usage regardless of uptime
- **Per-key isolation** — `defaultdict` keyed by `(pipeline_id, container_id)` guarantees zero cross-contamination
- **Graceful warm-up** — returns `None` until `MIN_SAMPLES` samples have been collected (first ~36 seconds)
- **`pd.DataFrame` conversion only at compute time** — avoids maintaining expensive DataFrame objects in memory per container

---

### Phase 7: ML Classifier + Control Loop + Cooldown + Executor + Registry

The decision-making and action-taking core of the system.

---

#### [NEW] [classifier.py](file:///c:/Github/Pulse/Pulse/backend/app/ml/classifier.py)

```python
import joblib
import numpy as np
from pathlib import Path
from typing import Optional
import logging
from app.api.schemas import FeatureVector, PredictionResult, PredictionState
from app.config import settings
from datetime import datetime

logger = logging.getLogger("pulse.ml.classifier")

# Human-readable labels for each state
STATE_LABELS = {
    0: "HEALTHY",
    1: "TRANSIENT_SPIKE",
    2: "IMPENDING_CRASH",
}

class Classifier:
    """Loads and runs the Random Forest classifier for container health prediction.

    The model expects a feature vector with 5 features:
    [cpu_1m_avg, cpu_5m_avg, mem_30s_delta, net_rx_1m_std, cpu_mem_ratio]

    Output: One of three states (0=HEALTHY, 1=TRANSIENT, 2=IMPENDING_CRASH)
    with a confidence score from predict_proba().
    """

    FEATURE_ORDER = [
        "cpu_1m_avg",
        "cpu_5m_avg",
        "mem_30s_delta",
        "net_rx_1m_std",
        "cpu_mem_ratio",
    ]

    def __init__(self):
        self.model = None
        self._model_path: str = settings.model_path

    def load_model(self) -> None:
        """Load the serialized .pkl model from disk.
        Called once during FastAPI lifespan startup.

        Raises:
            FileNotFoundError: If the model file doesn't exist
            Exception: If joblib fails to deserialize
        """
        path = Path(self._model_path)
        if not path.exists():
            logger.error(f"Model file not found: {path.absolute()}")
            raise FileNotFoundError(f"Model not found: {path}")

        self.model = joblib.load(path)
        logger.info(f"ML model loaded from {path} "
                     f"(type: {type(self.model).__name__})")

    def predict(self, features: FeatureVector) -> PredictionResult:
        """Run inference on a single feature vector.

        Steps:
        1. Extract the 5 features in the correct order
        2. Reshape to (1, 5) array for sklearn
        3. Call predict_proba() for confidence scores
        4. Take argmax as the predicted class
        5. Extract the confidence for the predicted class

        Args:
            features: The engineered FeatureVector from the feature engine

        Returns:
            PredictionResult with state, confidence, and feature context
        """
        if self.model is None:
            raise RuntimeError("Model not loaded. Call load_model() first.")

        # Step 1: Extract features in model's expected order
        feature_array = np.array([[
            features.cpu_1m_avg,
            features.cpu_5m_avg,
            features.mem_30s_delta,
            features.net_rx_1m_std,
            features.cpu_mem_ratio,
        ]])

        # Step 2: Get probability distribution across all 3 classes
        probabilities = self.model.predict_proba(feature_array)[0]

        # Step 3: Predicted class = highest probability
        predicted_state = int(np.argmax(probabilities))
        confidence = float(probabilities[predicted_state])

        result = PredictionResult(
            pipeline_id=features.pipeline_id,
            container_id=features.container_id,
            container_name=features.container_name,
            timestamp=features.timestamp,
            state=PredictionState(predicted_state),
            confidence=confidence,
            features=features,
            state_label=STATE_LABELS.get(predicted_state, "UNKNOWN"),
        )

        logger.debug(
            f"Prediction: {features.pipeline_id}/{features.container_name} "
            f"→ {result.state_label} (confidence={confidence:.3f})"
        )

        return result

# Singleton instance
classifier = Classifier()
```

---

#### [NEW] [registry.py](file:///c:/Github/Pulse/Pulse/backend/app/control/registry.py)

Pipeline Registry — in-memory dictionary backed by PostgreSQL:

```python
from typing import Dict, Optional, List
from sqlalchemy import text
from app.storage.database import db
from app.api.schemas import PipelineConfig
import logging

logger = logging.getLogger("pulse.control.registry")

class PipelineRegistry:
    """Maps pipeline_id → execution context for remediation routing.

    Architecture: In-memory dictionary backed by PostgreSQL.
    - On startup: load all pipelines from PostgreSQL into memory
    - On register/update: write to PostgreSQL, then update in-memory cache
    - On lookup: read from in-memory dict (O(1), zero DB latency)
    """

    def __init__(self):
        self._registry: Dict[str, PipelineConfig] = {}

    async def load_from_db(self) -> None:
        """Load all active pipelines from PostgreSQL into memory.
        Called once during FastAPI lifespan startup."""
        query = text("""
            SELECT pipeline_id, display_name, environment,
                   host, port, socket_path, docker_context,
                   credentials, is_active
            FROM pipeline_registry
            WHERE is_active = TRUE
        """)
        async with db.get_session() as session:
            result = await session.execute(query)
            rows = result.fetchall()
            for row in rows:
                config = PipelineConfig(
                    pipeline_id=row.pipeline_id,
                    display_name=row.display_name,
                    environment=row.environment,
                    host=row.host,
                    port=row.port,
                    socket_path=row.socket_path,
                    docker_context=row.docker_context,
                    credentials=row.credentials,
                    is_active=row.is_active,
                )
                self._registry[row.pipeline_id] = config

            logger.info(f"Pipeline registry loaded: {len(self._registry)} "
                        f"active pipeline(s)")

    async def register(self, config: PipelineConfig) -> None:
        """Register a new pipeline or update an existing one.

        Steps:
        1. Upsert into PostgreSQL (persistence)
        2. Update in-memory cache (fast lookup)
        """
        query = text("""
            INSERT INTO pipeline_registry
                (pipeline_id, display_name, environment, host, port,
                 socket_path, docker_context, credentials, is_active, updated_at)
            VALUES
                (:pid, :name, :env, :host, :port,
                 :socket, :ctx, :creds, :active, NOW())
            ON CONFLICT (pipeline_id)
            DO UPDATE SET
                display_name = EXCLUDED.display_name,
                environment = EXCLUDED.environment,
                host = EXCLUDED.host,
                port = EXCLUDED.port,
                socket_path = EXCLUDED.socket_path,
                docker_context = EXCLUDED.docker_context,
                credentials = EXCLUDED.credentials,
                is_active = EXCLUDED.is_active,
                updated_at = NOW()
        """)
        async with db.get_session() as session:
            await session.execute(query, {
                "pid": config.pipeline_id,
                "name": config.display_name,
                "env": config.environment,
                "host": config.host,
                "port": config.port,
                "socket": config.socket_path,
                "ctx": config.docker_context,
                "creds": None,  # TODO: encrypt credentials
                "active": config.is_active,
            })
            await session.commit()

        self._registry[config.pipeline_id] = config
        logger.info(f"Pipeline registered: {config.pipeline_id} "
                     f"→ {config.host}:{config.socket_path}")

    def lookup(self, pipeline_id: str) -> Optional[PipelineConfig]:
        """Lookup execution context by pipeline_id.
        O(1) in-memory dict lookup — no database query."""
        return self._registry.get(pipeline_id)

    def list_all(self) -> List[PipelineConfig]:
        """Return all registered pipelines."""
        return list(self._registry.values())

    async def deactivate(self, pipeline_id: str) -> bool:
        """Soft-delete a pipeline (mark as inactive)."""
        if pipeline_id not in self._registry:
            return False

        query = text("""
            UPDATE pipeline_registry
            SET is_active = FALSE, updated_at = NOW()
            WHERE pipeline_id = :pid
        """)
        async with db.get_session() as session:
            await session.execute(query, {"pid": pipeline_id})
            await session.commit()

        del self._registry[pipeline_id]
        logger.info(f"Pipeline deactivated: {pipeline_id}")
        return True

# Singleton instance
pipeline_registry = PipelineRegistry()
```

---

#### [NEW] [cooldown.py](file:///c:/Github/Pulse/Pulse/backend/app/control/cooldown.py)

Redis TTL cooldown manager — the anti-thrashing safety system:

```python
import redis.asyncio as aioredis
import logging
from app.config import settings

logger = logging.getLogger("pulse.control.cooldown")

class CooldownManager:
    """Prevents catastrophic scaling loops using Redis TTL keys.

    Key format: cooldown:{pipeline_id}:{container_id}
    
    CRITICAL: Keys are scoped by BOTH pipeline_id AND container_id.
    Without this, a cooldown on Pipeline A's checkout service could
    suppress a legitimate action on Pipeline B's payments service.

    Lifecycle:
    1. After remediation → SET key with TTL (default 300 seconds)
    2. Before remediation → CHECK if key exists
    3. If key exists → SUPPRESS action, log suppression
    4. After TTL expires → Redis auto-deletes key, actions resume
    """

    KEY_PREFIX = "cooldown"

    def __init__(self):
        self.redis: aioredis.Redis = None

    async def connect(self) -> None:
        """Initialize Redis connection for cooldown operations."""
        self.redis = aioredis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            decode_responses=True,
            socket_keepalive=True,
        )
        logger.info("Cooldown manager connected to Redis")

    async def disconnect(self) -> None:
        """Close Redis connection."""
        if self.redis:
            await self.redis.close()

    def _make_key(self, pipeline_id: str, container_id: str) -> str:
        """Build the cooldown key.
        Format: cooldown:{pipeline_id}:{container_id}"""
        return f"{self.KEY_PREFIX}:{pipeline_id}:{container_id}"

    async def is_cooling_down(
        self, pipeline_id: str, container_id: str
    ) -> bool:
        """Check if a cooldown is active for this container.

        Returns:
            True if cooldown key exists (action should be SUPPRESSED)
            False if no cooldown (action can proceed)
        """
        key = self._make_key(pipeline_id, container_id)
        exists = await self.redis.exists(key)
        if exists:
            ttl = await self.redis.ttl(key)
            logger.info(
                f"Cooldown ACTIVE: {key} (TTL={ttl}s remaining)"
            )
        return bool(exists)

    async def set_cooldown(
        self,
        pipeline_id: str,
        container_id: str,
        ttl_seconds: int = None,
    ) -> None:
        """Set a cooldown after executing a remediation action.

        Args:
            pipeline_id: The target pipeline
            container_id: The target container
            ttl_seconds: Override TTL (defaults to settings.cooldown_ttl_seconds)
        """
        ttl = ttl_seconds or settings.cooldown_ttl_seconds
        key = self._make_key(pipeline_id, container_id)
        await self.redis.setex(key, ttl, "active")
        logger.info(f"Cooldown SET: {key} (TTL={ttl}s)")

    async def get_remaining_ttl(
        self, pipeline_id: str, container_id: str
    ) -> int:
        """Get remaining cooldown time in seconds. Returns -1 if no cooldown."""
        key = self._make_key(pipeline_id, container_id)
        ttl = await self.redis.ttl(key)
        return ttl if ttl > 0 else -1

    async def clear_cooldown(
        self, pipeline_id: str, container_id: str
    ) -> bool:
        """Manually clear a cooldown (admin override)."""
        key = self._make_key(pipeline_id, container_id)
        deleted = await self.redis.delete(key)
        if deleted:
            logger.info(f"Cooldown CLEARED manually: {key}")
        return bool(deleted)

# Singleton instance
cooldown_manager = CooldownManager()
```

---

#### [NEW] [executor.py](file:///c:/Github/Pulse/Pulse/backend/app/control/executor.py)

Action Executor — fires Docker commands against the correct pipeline:

```python
import asyncio
import subprocess
import logging
from typing import Tuple
from app.api.schemas import PipelineConfig, ActionType

logger = logging.getLogger("pulse.control.executor")

class ActionExecutor:
    """Executes Docker remediation commands against a specific pipeline's
    execution context.

    Supported actions:
    - restart: docker restart {container_id}
    - scale_up: docker service scale {service}={replicas+1}
    - scale_down: docker service scale {service}={replicas-1}

    The executor resolves the target Docker host from the Pipeline Registry
    config and builds the command accordingly.
    """

    # Command timeout in seconds
    COMMAND_TIMEOUT = 30

    async def execute(
        self,
        action_type: ActionType,
        container_id: str,
        container_name: str,
        pipeline_config: PipelineConfig,
    ) -> Tuple[bool, str]:
        """Execute a remediation action.

        Args:
            action_type: The type of action (restart, scale_up, scale_down)
            container_id: Target container ID
            container_name: Target container name (for logging)
            pipeline_config: Execution context from Pipeline Registry

        Returns:
            Tuple of (success: bool, message: str)
        """
        command = self._build_command(
            action_type, container_id, container_name, pipeline_config
        )

        logger.info(
            f"Executing remediation: {action_type} on "
            f"{pipeline_config.pipeline_id}/{container_name}"
        )
        logger.debug(f"Command: {command}")

        try:
            # Run command asynchronously via subprocess
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=self.COMMAND_TIMEOUT,
            )

            stdout_str = stdout.decode().strip()
            stderr_str = stderr.decode().strip()

            if process.returncode == 0:
                msg = f"Success: {action_type} on {container_name}"
                if stdout_str:
                    msg += f" | stdout: {stdout_str}"
                logger.info(msg)
                return True, msg
            else:
                msg = (f"Failed (exit={process.returncode}): "
                       f"{action_type} on {container_name} | "
                       f"stderr: {stderr_str}")
                logger.error(msg)
                return False, msg

        except asyncio.TimeoutError:
            msg = (f"Timeout ({self.COMMAND_TIMEOUT}s): "
                   f"{action_type} on {container_name}")
            logger.error(msg)
            return False, msg

        except Exception as e:
            msg = f"Exception during {action_type}: {str(e)}"
            logger.exception(msg)
            return False, msg

    def _build_command(
        self,
        action_type: ActionType,
        container_id: str,
        container_name: str,
        config: PipelineConfig,
    ) -> str:
        """Build the Docker CLI command for the given action and target.

        For local Docker (socket_path is set):
            docker -H unix://{socket_path} restart {container_id}

        For remote Docker (host:port):
            docker -H tcp://{host}:{port} restart {container_id}
        """
        # Determine Docker host flag
        if config.socket_path and config.host in ("localhost", "127.0.0.1"):
            host_flag = f"-H unix://{config.socket_path}"
        else:
            host_flag = f"-H tcp://{config.host}:{config.port}"

        # Build command based on action type
        if action_type == ActionType.RESTART:
            return f"docker {host_flag} restart {container_id}"
        elif action_type == ActionType.SCALE_UP:
            # For Docker Swarm services
            return (f"docker {host_flag} service scale "
                    f"{container_name}=$(("
                    f"$(docker {host_flag} service inspect "
                    f"--format '{{{{.Spec.Mode.Replicated.Replicas}}}}' "
                    f"{container_name}) + 1))")
        elif action_type == ActionType.SCALE_DOWN:
            return (f"docker {host_flag} service scale "
                    f"{container_name}=$(("
                    f"$(docker {host_flag} service inspect "
                    f"--format '{{{{.Spec.Mode.Replicated.Replicas}}}}' "
                    f"{container_name}) - 1))")
        else:
            raise ValueError(f"Unknown action type: {action_type}")

# Singleton instance
action_executor = ActionExecutor()
```

---

#### [NEW] [loop.py](file:///c:/Github/Pulse/Pulse/backend/app/control/loop.py)

The Pipeline-Aware Control Loop — the orchestrator that ties prediction to action:

```python
import logging
from datetime import datetime
from app.api.schemas import (
    MetricPayload, FeatureVector, PredictionResult,
    PredictionState, ActionEvent, ActionType, ActionResult,
)
from app.ingestion.feature_engine import feature_engine
from app.ml.classifier import classifier
from app.control.registry import pipeline_registry
from app.control.cooldown import cooldown_manager
from app.control.executor import action_executor
from app.storage.timescale import timescale_writer
from app.storage.audit import audit_logger
from app.gateway.websocket import ws_manager
from app.config import settings

logger = logging.getLogger("pulse.control.loop")

class ControlLoop:
    """The central orchestration pipeline.

    This is the main data flow that runs on EVERY metric payload:

    ┌─────────────────────────────────────────────────────────────────┐
    │  Raw Metric (from Redis)                                        │
    │    → Feature Engineering (Pandas rolling windows)               │
    │      → Store raw + processed metrics (TimescaleDB)              │
    │        → ML Prediction (Random Forest)                          │
    │          → Broadcast to dashboard (WebSocket)                   │
    │            → If IMPENDING_CRASH:                                │
    │                → Check cooldown (Redis TTL)                     │
    │                  → Lookup pipeline context (Registry)           │
    │                    → Execute remediation (subprocess)           │
    │                      → Set cooldown (Redis TTL)                 │
    │                        → Log to audit trail (PostgreSQL)        │
    │                          → Broadcast action event (WebSocket)   │
    └─────────────────────────────────────────────────────────────────┘
    """

    async def process_metric(self, payload: MetricPayload) -> None:
        """Process a single metric payload through the entire pipeline.

        This is the callback registered with the Redis subscriber.
        Called for every metric from every container across the fleet.

        Args:
            payload: Validated MetricPayload from a C++ agent
        """
        try:
            # ── Step 1: Store raw metric in TimescaleDB ──
            await timescale_writer.insert_raw_metric(payload)

            # ── Step 2: Feature engineering ──
            features = feature_engine.ingest(payload)
            if features is None:
                # Still in warm-up period, not enough history
                # Broadcast raw metric to dashboard anyway
                await ws_manager.broadcast_metric(payload)
                return

            # ── Step 3: ML prediction ──
            prediction = classifier.predict(features)

            # ── Step 4: Store processed features + prediction ──
            await timescale_writer.insert_processed_features(
                features, prediction
            )

            # ── Step 5: Broadcast metric + prediction to dashboard ──
            await ws_manager.broadcast_metric(payload)
            await ws_manager.broadcast_prediction(prediction)

            # ── Step 6: Act on prediction ──
            if prediction.state == PredictionState.IMPENDING_CRASH:
                await self._handle_impending_crash(prediction, features)
            elif prediction.state == PredictionState.TRANSIENT_SPIKE:
                logger.info(
                    f"Transient spike: "
                    f"{prediction.pipeline_id}/{prediction.container_name} "
                    f"(confidence={prediction.confidence:.3f}) — no action"
                )

        except Exception as e:
            logger.exception(
                f"Error processing metric from "
                f"{payload.pipeline_id}/{payload.container_name}: {e}"
            )

    async def _handle_impending_crash(
        self, prediction: PredictionResult, features: FeatureVector
    ) -> None:
        """Handle an IMPENDING_CRASH prediction.

        Decision tree:
        1. Check cooldown → if active, SUPPRESS and log
        2. Lookup Pipeline Registry → resolve execution context
        3. Execute remediation → docker restart
        4. Set cooldown → prevent thrashing
        5. Log to audit → permanent record
        6. Broadcast action → live dashboard update
        """
        pipeline_id = prediction.pipeline_id
        container_id = prediction.container_id

        logger.warning(
            f"🔴 IMPENDING_CRASH detected: "
            f"{pipeline_id}/{prediction.container_name} "
            f"(confidence={prediction.confidence:.3f})"
        )

        # ── Step 6a: Check cooldown ──
        is_cooling = await cooldown_manager.is_cooling_down(
            pipeline_id, container_id
        )
        if is_cooling:
            ttl = await cooldown_manager.get_remaining_ttl(
                pipeline_id, container_id
            )
            logger.info(
                f"🛑 Action SUPPRESSED (cooldown active, "
                f"TTL={ttl}s): {pipeline_id}/{container_id}"
            )
            # Log suppression to audit
            event = ActionEvent(
                pipeline_id=pipeline_id,
                container_id=container_id,
                container_name=prediction.container_name,
                timestamp=datetime.utcnow(),
                action_type=ActionType.RESTART,
                confidence=prediction.confidence,
                prediction_state=PredictionState.IMPENDING_CRASH,
                features_snapshot=features.model_dump(),
                result=ActionResult.SUPPRESSED,
                error_message=f"Cooldown active (TTL={ttl}s remaining)",
                cooldown_set=False,
                cooldown_ttl_sec=0,
            )
            await audit_logger.log_action(event)
            await ws_manager.broadcast_action(event)
            return

        # ── Step 6b: Lookup Pipeline Registry ──
        pipeline_config = pipeline_registry.lookup(pipeline_id)
        if pipeline_config is None:
            logger.error(
                f"Pipeline not found in registry: {pipeline_id}. "
                f"Cannot execute remediation."
            )
            return

        # ── Step 6c: Execute remediation ──
        success, message = await action_executor.execute(
            action_type=ActionType.RESTART,
            container_id=container_id,
            container_name=prediction.container_name,
            pipeline_config=pipeline_config,
        )

        # ── Step 6d: Set cooldown ──
        if success:
            await cooldown_manager.set_cooldown(
                pipeline_id, container_id,
                ttl_seconds=settings.cooldown_ttl_seconds,
            )

        # ── Step 6e: Log to audit trail ──
        event = ActionEvent(
            pipeline_id=pipeline_id,
            container_id=container_id,
            container_name=prediction.container_name,
            timestamp=datetime.utcnow(),
            action_type=ActionType.RESTART,
            confidence=prediction.confidence,
            prediction_state=PredictionState.IMPENDING_CRASH,
            features_snapshot=features.model_dump(),
            result=ActionResult.SUCCESS if success else ActionResult.FAILED,
            error_message=None if success else message,
            cooldown_set=success,
            cooldown_ttl_sec=settings.cooldown_ttl_seconds if success else 0,
        )
        action_id = await audit_logger.log_action(event)

        # ── Step 6f: Broadcast action event to dashboard ──
        await ws_manager.broadcast_action(event)

        logger.info(
            f"{'✅' if success else '❌'} Remediation "
            f"{'completed' if success else 'FAILED'}: "
            f"{pipeline_id}/{prediction.container_name} "
            f"(action_id={action_id})"
        )

# Singleton instance
control_loop = ControlLoop()
```

---

### Phase 8: WebSocket Gateway + REST API + FastAPI Main Application

The real-time communication layer and the application entry point.

---

#### [NEW] [websocket.py](file:///c:/Github/Pulse/Pulse/backend/app/gateway/websocket.py)

WebSocket connection manager — broadcast to all connected dashboards:

```python
import asyncio
import orjson
import logging
from typing import List, Set
from fastapi import WebSocket
from app.api.schemas import MetricPayload, PredictionResult, ActionEvent

logger = logging.getLogger("pulse.gateway.websocket")

class WebSocketManager:
    """Manages all active WebSocket connections and broadcasts events.

    All data is PUSHED from server to client — zero polling architecture.

    Message types:
    - "metric": Raw metric data for live charts
    - "prediction": ML prediction result (state + confidence)
    - "action": Remediation action event for action feed
    """

    def __init__(self):
        self._connections: Set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        """Accept a new WebSocket connection from a dashboard client."""
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)
        logger.info(f"WebSocket connected. "
                     f"Active connections: {len(self._connections)}")

    async def disconnect(self, websocket: WebSocket) -> None:
        """Remove a disconnected WebSocket client."""
        async with self._lock:
            self._connections.discard(websocket)
        logger.info(f"WebSocket disconnected. "
                     f"Active connections: {len(self._connections)}")

    async def _broadcast(self, message: dict) -> None:
        """Broadcast a JSON message to all connected clients.
        Silently removes clients that have disconnected."""
        if not self._connections:
            return

        data = orjson.dumps(message).decode()
        disconnected = set()

        async with self._lock:
            for ws in self._connections:
                try:
                    await ws.send_text(data)
                except Exception:
                    disconnected.add(ws)

            # Clean up dead connections
            self._connections -= disconnected

    async def broadcast_metric(self, payload: MetricPayload) -> None:
        """Push a raw metric update to all dashboards."""
        await self._broadcast({
            "type": "metric",
            "data": payload.model_dump(mode="json"),
            "timestamp": payload.timestamp.isoformat(),
        })

    async def broadcast_prediction(self, prediction: PredictionResult) -> None:
        """Push an ML prediction to all dashboards."""
        await self._broadcast({
            "type": "prediction",
            "data": {
                "pipeline_id": prediction.pipeline_id,
                "container_id": prediction.container_id,
                "container_name": prediction.container_name,
                "state": prediction.state,
                "state_label": prediction.state_label,
                "confidence": prediction.confidence,
                "features": prediction.features.model_dump(mode="json"),
            },
            "timestamp": prediction.timestamp.isoformat(),
        })

    async def broadcast_action(self, action: ActionEvent) -> None:
        """Push a remediation action event to all dashboards."""
        await self._broadcast({
            "type": "action",
            "data": action.model_dump(mode="json"),
            "timestamp": action.timestamp.isoformat(),
        })

    @property
    def connection_count(self) -> int:
        """Number of active WebSocket connections."""
        return len(self._connections)

# Singleton instance
ws_manager = WebSocketManager()
```

---

#### [NEW] [routes.py](file:///c:/Github/Pulse/Pulse/backend/app/api/routes.py)

REST API endpoints for the dashboard and administration:

```python
from fastapi import APIRouter, HTTPException, Query
from typing import Optional
from app.api.schemas import (
    PipelineConfig, PipelineCreateRequest, PipelineListResponse,
)
from app.control.registry import pipeline_registry
from app.storage.timescale import timescale_writer
from app.storage.audit import audit_logger
from app.ingestion.feature_engine import feature_engine
from app.control.cooldown import cooldown_manager

router = APIRouter(prefix="/api", tags=["Pulse API"])

# ── Pipeline Registry Endpoints ──

@router.get("/pipelines", response_model=PipelineListResponse)
async def list_pipelines():
    """List all registered pipelines."""
    pipelines = pipeline_registry.list_all()
    return PipelineListResponse(pipelines=pipelines, total=len(pipelines))

@router.post("/pipelines", response_model=PipelineConfig, status_code=201)
async def register_pipeline(request: PipelineCreateRequest):
    """Register a new pipeline in the registry.

    Example:
        POST /api/pipelines
        {
            "pipeline_id": "staging-checkout",
            "display_name": "Staging Checkout",
            "environment": "staging",
            "host": "10.0.1.5",
            "socket_path": "/var/run/docker.sock"
        }
    """
    config = PipelineConfig(
        pipeline_id=request.id,
        display_name=request.display_name,
        environment=request.environment,
        host=request.host,
        port=request.port,
        socket_path=request.socket_path,
        docker_context=request.docker_context,
    )
    await pipeline_registry.register(config)
    return config

@router.delete("/pipelines/{pipeline_id}", status_code=204)
async def deactivate_pipeline(pipeline_id: str):
    """Deactivate (soft-delete) a pipeline."""
    success = await pipeline_registry.deactivate(pipeline_id)
    if not success:
        raise HTTPException(status_code=404, detail="Pipeline not found")

# ── Metrics Endpoints ──

@router.get("/metrics/{pipeline_id}/{container_id}")
async def get_container_metrics(
    pipeline_id: str,
    container_id: str,
    limit: int = Query(default=100, ge=1, le=1000),
):
    """Get recent raw metrics for a specific container."""
    metrics = await timescale_writer.query_recent_metrics(
        pipeline_id, container_id, limit
    )
    return {"metrics": metrics, "total": len(metrics)}

# ── Action Log Endpoints ──

@router.get("/actions")
async def get_actions(
    pipeline_id: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=500),
):
    """Get recent remediation actions, optionally filtered by pipeline."""
    actions = await audit_logger.get_recent_actions(pipeline_id, limit)
    return {"actions": actions, "total": len(actions)}

# ── Cooldown Management ──

@router.get("/cooldown/{pipeline_id}/{container_id}")
async def check_cooldown(pipeline_id: str, container_id: str):
    """Check cooldown status for a specific container."""
    is_active = await cooldown_manager.is_cooling_down(
        pipeline_id, container_id
    )
    ttl = await cooldown_manager.get_remaining_ttl(
        pipeline_id, container_id
    )
    return {
        "pipeline_id": pipeline_id,
        "container_id": container_id,
        "cooldown_active": is_active,
        "ttl_remaining_sec": ttl,
    }

@router.delete("/cooldown/{pipeline_id}/{container_id}")
async def clear_cooldown(pipeline_id: str, container_id: str):
    """Manually clear a cooldown (admin override)."""
    cleared = await cooldown_manager.clear_cooldown(
        pipeline_id, container_id
    )
    return {"cleared": cleared}

# ── Health & Debug ──

@router.get("/health")
async def health_check():
    """Health check endpoint for Docker / load balancer probes."""
    return {
        "status": "healthy",
        "service": "pulse-backend",
        "version": "2.0.0",
    }

@router.get("/debug/feature-buffers")
async def debug_feature_buffers():
    """Debug endpoint: show feature engine buffer fill levels."""
    return feature_engine.get_buffer_status()
```

---

#### [NEW] [main.py](file:///c:/Github/Pulse/Pulse/backend/app/main.py)

The FastAPI application entry point — ties everything together:

```python
import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.storage.database import db
from app.ingestion.subscriber import redis_subscriber
from app.ingestion.feature_engine import feature_engine
from app.ml.classifier import classifier
from app.control.registry import pipeline_registry
from app.control.cooldown import cooldown_manager
from app.control.loop import control_loop
from app.gateway.websocket import ws_manager
from app.api.routes import router

# ── Logging Configuration ──
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper()),
    format="[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("pulse.main")

# ── Application Lifespan (startup/shutdown) ──

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application startup and shutdown lifecycle.

    STARTUP (order matters):
    1. Connect to PostgreSQL/TimescaleDB
    2. Connect to Redis (for cooldowns)
    3. Load Pipeline Registry from database into memory
    4. Load ML model from .pkl file
    5. Connect Redis Subscriber to telemetry channels
    6. Register the control loop as the metric callback
    7. Start the subscriber listener as a background task

    SHUTDOWN:
    1. Stop Redis subscriber
    2. Disconnect cooldown manager
    3. Disconnect database
    """
    logger.info("🚀 Pulse Control Engine starting up...")

    # Step 1: Database
    await db.connect()
    logger.info("✅ Database connected")

    # Step 2: Redis cooldown
    await cooldown_manager.connect()
    logger.info("✅ Cooldown manager connected")

    # Step 3: Pipeline Registry
    await pipeline_registry.load_from_db()
    logger.info("✅ Pipeline registry loaded")

    # Step 4: ML Model
    try:
        classifier.load_model()
        logger.info("✅ ML model loaded")
    except FileNotFoundError:
        logger.warning("⚠️ ML model not found — predictions disabled. "
                        "Run create_dummy_model.py or train the real model.")

    # Step 5: Redis Subscriber
    await redis_subscriber.connect()
    logger.info("✅ Redis subscriber connected")

    # Step 6: Register control loop callback
    redis_subscriber.on_metric(control_loop.process_metric)
    logger.info("✅ Control loop registered")

    # Step 7: Start subscriber listener as background task
    subscriber_task = asyncio.create_task(redis_subscriber.listen())
    logger.info("✅ Subscriber listener started")

    logger.info("🧠 Pulse Control Engine is ONLINE")

    yield  # ── Application runs here ──

    # ── Shutdown ──
    logger.info("🛑 Pulse Control Engine shutting down...")
    subscriber_task.cancel()
    try:
        await subscriber_task
    except asyncio.CancelledError:
        pass
    await redis_subscriber.disconnect()
    await cooldown_manager.disconnect()
    await db.disconnect()
    logger.info("👋 Pulse Control Engine shutdown complete")

# ── FastAPI Application ──

app = FastAPI(
    title="Pulse Control Engine",
    description="Predictive Self-Healing in Containerized Environments",
    version="2.0.0",
    lifespan=lifespan,
)

# ── CORS Middleware ──
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── REST API Routes ──
app.include_router(router)

# ── WebSocket Endpoint ──
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time dashboard connections.

    Connected clients receive three types of pushed events:
    - metric: Raw metric data (every 3 seconds per container)
    - prediction: ML classification result
    - action: Remediation action event
    """
    await ws_manager.connect(websocket)
    try:
        while True:
            # Keep connection alive — we don't expect client messages
            # but we need to listen for disconnection
            await websocket.receive_text()
    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket)
```

---

#### [NEW] [Dockerfile](file:///c:/Github/Pulse/Pulse/backend/Dockerfile)

Production-ready Docker image:

```dockerfile
FROM python:3.11-slim

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    docker.io \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ app/

# Expose API port
EXPOSE 8000

# Run with Uvicorn
CMD ["uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--log-level", "info", \
     "--access-log"]
```

---

#### [NEW] [create_dummy_model.py](file:///c:/Github/Pulse/Pulse/backend/scripts/create_dummy_model.py)

Temporary placeholder model for development until Layer 3 is built:

```python
"""Creates a dummy Random Forest model for Layer 2 development.

This model produces random but structurally valid predictions.
It will be replaced by the real trained model from Layer 3.

Usage:
    python -m scripts.create_dummy_model
"""
import numpy as np
from sklearn.ensemble import RandomForestClassifier
import joblib
from pathlib import Path

# Generate synthetic training data
np.random.seed(42)
n_samples = 300
X = np.random.rand(n_samples, 5)  # 5 features
y = np.random.choice([0, 1, 2], n_samples, p=[0.7, 0.2, 0.1])

# Train a simple model
model = RandomForestClassifier(n_estimators=100, max_depth=10, random_state=42)
model.fit(X, y)

# Save to the expected path
output_path = Path("app/ml/models/devops_rf_model.pkl")
output_path.parent.mkdir(parents=True, exist_ok=True)
joblib.dump(model, output_path)

print(f"Dummy model saved to {output_path}")
print(f"Feature names expected: [cpu_1m_avg, cpu_5m_avg, mem_30s_delta, "
      f"net_rx_1m_std, cpu_mem_ratio]")
print(f"Classes: {model.classes_}")
```

---

## Complete File Summary

| # | File | Type | Component |
|---|---|---|---|
| 1 | `backend/requirements.txt` | [NEW] | Dependencies |
| 2 | `backend/.env.example` | [NEW] | Configuration |
| 3 | `backend/.dockerignore` | [NEW] | Build config |
| 4 | `backend/Dockerfile` | [NEW] | Container build |
| 5 | `backend/app/config.py` | [NEW] | Settings management |
| 6 | `backend/app/api/schemas.py` | [NEW] | Pydantic models |
| 7 | `backend/app/api/routes.py` | [NEW] | REST API endpoints |
| 8 | `backend/app/storage/database.py` | [NEW] | SQLAlchemy async engine |
| 9 | `backend/app/storage/timescale.py` | [NEW] | TimescaleDB metric writer |
| 10 | `backend/app/storage/audit.py` | [NEW] | PostgreSQL audit logger |
| 11 | `backend/app/ingestion/subscriber.py` | [NEW] | Redis Pub/Sub fan-in |
| 12 | `backend/app/ingestion/feature_engine.py` | [NEW] | Pandas rolling features |
| 13 | `backend/app/ml/classifier.py` | [NEW] | Random Forest inference |
| 14 | `backend/app/control/loop.py` | [NEW] | Control loop orchestrator |
| 15 | `backend/app/control/registry.py` | [NEW] | Pipeline Registry |
| 16 | `backend/app/control/cooldown.py` | [NEW] | Redis TTL cooldown |
| 17 | `backend/app/control/executor.py` | [NEW] | Docker command executor |
| 18 | `backend/app/gateway/websocket.py` | [NEW] | WebSocket broadcast |
| 19 | `backend/app/main.py` | [NEW] | FastAPI entry point |
| 20 | `backend/scripts/create_dummy_model.py` | [NEW] | Placeholder ML model |
| 21 | `infrastructure/config/init.sql` | [NEW] | Database schema DDL |
| 22 | `infrastructure/docker-compose.yml` | [MODIFY] | Add TimescaleDB + backend services |

**Total: 20 new files + 1 modified file**

---

## Verification Plan

### Phase-by-Phase Testing

#### Phase 2: Database
```bash
# Start TimescaleDB
docker compose -f infrastructure/docker-compose.yml up -d timescaledb

# Verify schema was created
docker exec -it $(docker compose ps -q timescaledb) \
    psql -U pulse -d pulse_db -c "\dt"
# Expected: raw_metrics, processed_features, action_log, pipeline_registry

# Verify hypertables
docker exec -it $(docker compose ps -q timescaledb) \
    psql -U pulse -d pulse_db -c "SELECT * FROM timescaledb_information.hypertables;"
# Expected: raw_metrics and processed_features listed
```

#### Phase 5: Redis Subscriber
```bash
# Start Redis + backend
docker compose -f infrastructure/docker-compose.yml up -d redis
# Run backend locally
cd backend && uvicorn app.main:app --reload

# In another terminal, publish a test metric
redis-cli PUBLISH pulse:telemetry:dev-local '{"pipeline_id":"dev-local","container_id":"abc123","container_name":"test-web","timestamp":"2026-08-17T12:00:00Z","metrics":{"cpu_usage_pct":45.2,"memory_usage_mb":256.0,"memory_limit_mb":512.0,"disk_read_bytes":1024,"disk_write_bytes":512,"network_rx_bytes":2048,"network_tx_bytes":1024,"tcp_connections":42,"packet_drops":0}}'

# Verify backend logs show: "Processing metric from dev-local/test-web"
```

#### Phase 8: REST API
```bash
# List pipelines
curl http://localhost:8000/api/pipelines

# Register a pipeline
curl -X POST http://localhost:8000/api/pipelines \
  -H "Content-Type: application/json" \
  -d '{"pipeline_id":"staging-checkout","display_name":"Staging Checkout","environment":"staging","host":"10.0.1.5"}'

# Health check
curl http://localhost:8000/api/health

# Check feature buffer status
curl http://localhost:8000/api/debug/feature-buffers
```

#### Phase 8: WebSocket
```bash
# Connect to WebSocket (using websocat or wscat)
wscat -c ws://localhost:8000/ws
# Expected: receive JSON messages as metrics flow through the system
```

### End-to-End Integration Test

```bash
# 1. Start full stack
docker compose -f infrastructure/docker-compose.yml up -d

# 2. Generate dummy model
docker exec pulse-backend python -m scripts.create_dummy_model

# 3. Publish simulated metrics (50 messages to build up feature buffer)
for i in $(seq 1 50); do
  redis-cli PUBLISH pulse:telemetry:dev-local \
    "{\"pipeline_id\":\"dev-local\",\"container_id\":\"abc123\",\"container_name\":\"test-web\",\"timestamp\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\",\"metrics\":{\"cpu_usage_pct\":$(echo "scale=1; $RANDOM % 100" | bc),\"memory_usage_mb\":256.0,\"memory_limit_mb\":512.0,\"disk_read_bytes\":1024,\"disk_write_bytes\":512,\"network_rx_bytes\":$RANDOM,\"network_tx_bytes\":1024,\"tcp_connections\":42,\"packet_drops\":0}}"
  sleep 0.1
done

# 4. Verify data in TimescaleDB
docker exec -it $(docker compose ps -q timescaledb) \
    psql -U pulse -d pulse_db -c "SELECT count(*) FROM raw_metrics;"
# Expected: ~50 rows

# 5. Verify processed features
docker exec -it $(docker compose ps -q timescaledb) \
    psql -U pulse -d pulse_db -c "SELECT count(*) FROM processed_features;"
# Expected: ~38 rows (50 - 12 warm-up samples)

# 6. Verify REST API returns data
curl http://localhost:8000/api/metrics/dev-local/abc123?limit=5
curl http://localhost:8000/api/actions?limit=10
```

### Manual Verification Checklist

- [ ] FastAPI starts cleanly with all 7 startup steps logged
- [ ] Redis subscriber receives messages from `pulse:telemetry:*` pattern
- [ ] Feature engine warm-up: first 12 samples return no features (logged as debug)
- [ ] Feature engine: sample 13+ produce valid `FeatureVector` with all 5 features
- [ ] ML classifier produces predictions with confidence scores
- [ ] WebSocket clients receive `metric`, `prediction`, and `action` message types
- [ ] Cooldown: after a crash prediction triggers restart, subsequent crash predictions are suppressed for 300s
- [ ] Audit log: every action (success, failed, suppressed) is recorded in PostgreSQL
- [ ] Pipeline Registry: `GET /api/pipelines` returns the default `dev-local` pipeline
- [ ] Pipeline Registry: `POST /api/pipelines` adds a new pipeline to both DB and in-memory cache
- [ ] Graceful shutdown: `SIGTERM` cleanly disconnects all services with no errors

