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

from pydantic import BaseModel, Field, field_validator
from typing import Optional, Dict, Any, List
from datetime import datetime
from enum import IntEnum, Enum
import re


# ═══════════════════════════════════════════════════════════════════
# Enums
# ═══════════════════════════════════════════════════════════════════

class PredictionState(IntEnum):
    """ML classifier output states.

    Map directly to the Random Forest's class labels:
      0 = Normal operating range
      1 = High load detected, pattern indicates natural recovery
      2 = Sustained exhaustion — failure predicted within ~3 minutes
    """
    HEALTHY = 0
    TRANSIENT_SPIKE = 1
    IMPENDING_CRASH = 2


class ActionType(str, Enum):
    """Types of remediation actions the system can execute."""
    RESTART    = "restart"
    SCALE_UP   = "scale_up"
    SCALE_DOWN = "scale_down"


class ActionResult(str, Enum):
    """Outcome of a remediation action."""
    SUCCESS    = "success"      # Docker command succeeded
    FAILED     = "failed"       # Docker command failed (non-zero exit / timeout)
    SUPPRESSED = "suppressed"   # Action blocked by cooldown


# ═══════════════════════════════════════════════════════════════════
# Metric Payload (from C++ Agent via Redis)
# ═══════════════════════════════════════════════════════════════════

class MetricData(BaseModel):
    """Inner metrics object matching the C++ agent's JSON schema.

    Supports both v1 (original) and v2 (enriched) payloads.
    v2 fields are Optional with defaults for backward compatibility.
    """
    cpu_usage_pct:    float                 # 0.0 – N*100.0
    memory_usage_mb:  float                 # Current RSS in MB
    memory_limit_mb:  float                 # Container memory limit in MB
    memory_usage_pct: float = 0.0           # (v2) Pre-computed usage/limit %
    disk_read_bytes:  int                   # Cumulative bytes read
    disk_write_bytes: int                   # Cumulative bytes written
    network_rx_bytes: int                   # Cumulative bytes received
    network_tx_bytes: int                   # Cumulative bytes transmitted
    tcp_connections:  int                   # Currently open TCP connections
    packet_drops:     int                   # rx_dropped + tx_dropped
    pids_current:     int = 0               # (v2) Running process count


class MetricPayload(BaseModel):
    """Complete metric payload as published by the C++ agent.

    Supports both v1 and v2 agent payloads through Optional fields.

    v1 fields (always present):
      pipeline_id, container_id, container_name, timestamp, metrics

    v2 fields (present from improved agents):
      agent_version, host_hostname, collection_duration_ms
    """
    pipeline_id:    str
    container_id:   str
    container_name: str
    timestamp:      datetime | str
    metrics:        MetricData

    # v2 enrichment fields (backward compatible with defaults)
    agent_version:         str = "unknown"
    host_hostname:         str = "unknown"
    collection_duration_ms: int = 0


# ═══════════════════════════════════════════════════════════════════
# Feature Vector (output of Feature Engineering)
# ═══════════════════════════════════════════════════════════════════

class FeatureVector(BaseModel):
    """Engineered features fed to the ML model.

    v2 introduces 17 time-aware features (see ml.contracts.FEATURE_ORDER).
    The engine computes windows from elapsed time, not row count, and derives
    rates from cumulative counters with explicit reset handling.

    The five original v1 field names are retained for backward compatibility
    with downstream consumers (classifier, Timescale storage) until Part 7/8
    migrates them. Where a v1 name matches a v2 name (cpu_1m_avg, cpu_5m_avg)
    it is the same field; the remaining v1 names are aliases populated from
    their v2 equivalents.
    """
    pipeline_id:    str
    container_id:   str
    container_name: str
    timestamp:      datetime | str

    # ── v1 core features (retained for backward compat) ──
    cpu_1m_avg:    float
    cpu_5m_avg:    float
    mem_30s_delta: float
    net_rx_1m_std: float
    cpu_mem_ratio: float

    # ── v2 time-aware features (canonical contracts.FEATURE_ORDER) ──
    # cpu_1m_avg and cpu_5m_avg above ARE the v2 fields (same name).
    cpu_current:              float = 0.0
    cpu_1m_std:               float = 0.0
    cpu_1m_max:               float = 0.0
    cpu_trend_1m_pct_per_min: float = 0.0
    memory_utilization_pct:   float = 0.0
    memory_limit_known:       float = 0.0
    mem_30s_delta_mb:         float = 0.0
    mem_30s_delta_pct:        float = 0.0
    mem_5m_slope_mb_per_min:  float = 0.0
    net_rx_rate_1m_avg_bps:   float = 0.0
    net_rx_rate_1m_std_bps:   float = 0.0
    net_tx_rate_1m_avg_bps:   float = 0.0
    packet_drop_rate_1m:      float = 0.0
    disk_io_rate_1m_bps:      float = 0.0
    pids_delta_5m:            float = 0.0

    # Pass-through for dashboard
    raw_cpu:        float
    raw_memory_mb:  float
    raw_memory_pct: float = 0.0   # (v2)
    raw_pids:       int   = 0     # (v2)


# ═══════════════════════════════════════════════════════════════════
# Prediction Result
# ═══════════════════════════════════════════════════════════════════

class PredictionResult(BaseModel):
    """Output of the ML classifier for a single container evaluation.

    Contains the predicted state (0/1/2), the model's confidence in that
    prediction, and the full feature vector that produced it — critical
    for audit compliance and debugging false positives.
    """
    pipeline_id:    str
    container_id:   str
    container_name: str
    timestamp:      datetime
    state:          PredictionState             # 0, 1, or 2
    confidence:     float = Field(ge=0.0, le=1.0)
    features:       FeatureVector
    state_label:    str                         # "HEALTHY" | "TRANSIENT_SPIKE" | "IMPENDING_CRASH"


# ═══════════════════════════════════════════════════════════════════
# Action Event (for audit log + WebSocket push)
# ═══════════════════════════════════════════════════════════════════

class ActionEvent(BaseModel):
    """Record of an autonomous remediation action.

    Every action — successful, failed, or suppressed — is recorded
    with full context. This is the source of truth for compliance audits.
    """
    pipeline_id:       str
    container_id:      str
    container_name:    str
    timestamp:         datetime
    action_type:       ActionType
    confidence:        float
    prediction_state:  PredictionState
    features_snapshot: Dict[str, Any]           # Full feature vector at decision time
    result:            ActionResult
    error_message:     Optional[str] = None
    cooldown_set:      bool = True
    cooldown_ttl_sec:  int  = 300


# ═══════════════════════════════════════════════════════════════════
# Pipeline Registry
# ═══════════════════════════════════════════════════════════════════

# Docker's plaintext, unauthenticated Engine API port. Remote pipelines must use
# the TLS port (2376); pipeline_registry enforces the same rule with a CHECK
# constraint (Phase 3), this keeps the API from surfacing it as a 500.
PLAINTEXT_DOCKER_API_PORT = 2375
DEFAULT_DOCKER_TLS_PORT   = 2376

# A pipeline_id reaches Docker CLI arguments, Redis stream keys and SQL bind
# parameters. Restricting it to this character set keeps each of those
# paths injection-safe; the executor validates against the same pattern.
PIPELINE_ID_PATTERN = re.compile(r"^[a-zA-Z0-9._-]+$")


class PipelineConfig(BaseModel):
    """Execution context for a monitored pipeline.

    Contains everything needed to route remediation commands
    to the correct Docker host.
    """
    pipeline_id:           str
    display_name:          str
    environment:           str = "production"   # production | staging | development
    host:                  str
    port:                  int = DEFAULT_DOCKER_TLS_PORT
    socket_path:           Optional[str] = None     # No default — explicit per pipeline (Phase 3)
    docker_context:        Optional[str] = None
    is_active:             bool = True
    cooldown_ttl_override: Optional[int] = None     # (v2) Per-pipeline cooldown TTL


class PipelineCreateRequest(BaseModel):
    """Request body for POST /api/pipelines"""
    pipeline_id:           str
    display_name:          str
    environment:           str = "production"
    host:                  str
    port:                  int = DEFAULT_DOCKER_TLS_PORT
    socket_path:           Optional[str] = None
    docker_context:        Optional[str] = None
    cooldown_ttl_override: Optional[int] = None

    @field_validator("port")
    @classmethod
    def _reject_plaintext_docker_port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("port must be between 1 and 65535")
        if value == PLAINTEXT_DOCKER_API_PORT:
            raise ValueError(
                f"port {PLAINTEXT_DOCKER_API_PORT} is Docker's unauthenticated "
                f"plaintext API; use the TLS port {DEFAULT_DOCKER_TLS_PORT}"
            )
        return value


class PipelineListResponse(BaseModel):
    """Response for GET /api/pipelines"""
    pipelines: List[PipelineConfig]
    total:     int


# ═══════════════════════════════════════════════════════════════════
# WebSocket Messages
# ═══════════════════════════════════════════════════════════════════

class WSMessage(BaseModel):
    """Envelope for all WebSocket pushes.

    All three message types follow this structure:
      { "type": "metric|prediction|action", "data": {...}, "timestamp": "..." }
    """
    type:      str                  # "metric" | "prediction" | "action"
    data:      Dict[str, Any]
    timestamp: datetime


# ═══════════════════════════════════════════════════════════════════
# REST API — Pagination & Fleet Status
# ═══════════════════════════════════════════════════════════════════

class PaginatedResponse(BaseModel):
    """Generic paginated response wrapper."""
    items:  List[Dict[str, Any]]
    total:  int
    limit:  int
    offset: int


class FleetStatus(BaseModel):
    """Fleet-wide status summary for the dashboard."""
    total_pipelines:           int
    active_pipelines:          int
    total_containers_tracked:  int
    active_cooldowns:          int
    predictions_last_minute:   Dict[str, int]  # {"HEALTHY": N, "TRANSIENT": N, "CRASH": N}
    websocket_connections:     int


class ComponentHealth(BaseModel):
    """Health status of a single system component."""
    name:       str
    status:     str                             # "healthy" | "degraded" | "unavailable"
    message:    str = ""
    latency_ms: Optional[float] = None


class SystemHealth(BaseModel):
    """Full system health report."""
    status:          str                        # "healthy" | "degraded" | "unavailable"
    version:         str
    uptime_seconds:  float
    components:      List[ComponentHealth]
